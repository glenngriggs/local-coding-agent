# The agent's four tools and the JSON schemas the model sees for them, plus
# search_memory when the knowledge base is turned on.
# Every path is relative to the workspace root and can't leave it. Anything
# that goes wrong comes back as an error result for the model to read,
# never as an exception that ends the run.

import functools
import os
import shlex
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from assistant.client import ToolCall
from assistant.memory import kb
from assistant.pair.context import ContextError, resolve_in_root

# Only the tail of command output goes back to the model. Test runners put
# the failures and the summary at the end, and 6000 characters is roughly
# 1500 tokens, which leaves room in a small context window.
MAX_COMMAND_OUTPUT = 6000
# Bigger files are cut so one read can't fill the whole context.
MAX_FILE_CHARS = 20000
# The only environment variables commands get from us. Everything else
# (API keys, tokens, cloud credentials) stays out of code the model wrote.
ENV_ALLOWLIST = ("PATH", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR", "VIRTUAL_ENV", "PYTHONPATH")


def _schema(name: str, description: str, params: dict[str, str]) -> dict:
    # All our parameters are required strings, so the schema only needs a
    # name and a description for each one.
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": {
                    key: {"type": "string", "description": text} for key, text in params.items()
                },
                "required": list(params),
            },
        },
    }


TOOL_SCHEMAS = [
    _schema(
        "read_file",
        "Read a text file from the repository.",
        {"path": "File path relative to the repository root, like src/app.py"},
    ),
    _schema(
        "write_file",
        "Create or overwrite a file. Send the complete new contents of the file, not a diff.",
        {
            "path": "File path relative to the repository root",
            "content": "The full contents to write",
        },
    ),
    _schema(
        "run_command",
        "Run a command in the repository root and get its exit code and output. "
        "No shell: pipes, redirects, && and ; are not supported. Example: pytest -q",
        {"command": "The command line to run, like: pytest -q"},
    ),
    _schema(
        "finish",
        "Call this when the task is done (or can't be done) to end the run.",
        {"summary": "One or two sentences on what you changed and whether the tests pass"},
    ),
]

# Only sent to the model when memory.enabled is on in config.yaml
SEARCH_MEMORY_SCHEMA = _schema(
    "search_memory",
    "Search the project's knowledge base of notes and get the best matching pages. "
    "Read-only. Useful for project conventions and past decisions.",
    {"query": "A few keywords, like: retry policy timeouts"},
)

TOOL_PARAMS = {
    schema["function"]["name"]: schema["function"]["parameters"]["required"]
    for schema in [*TOOL_SCHEMAS, SEARCH_MEMORY_SCHEMA]
}


class ToolError(Exception):
    pass


@dataclass
class ToolResult:
    output: str
    is_error: bool = False


def check_arguments(call: ToolCall) -> str | None:
    # Returns a message for the model if the call can't be run as sent.
    # Arguments that didn't parse as JSON arrive here as the raw string.
    if call.name not in TOOL_PARAMS:
        return f"unknown tool {call.name!r}. Available tools: {', '.join(TOOL_PARAMS)}"
    if not isinstance(call.arguments, dict):
        return f"arguments must be a JSON object, got: {str(call.arguments)[:200]}"
    for key in TOOL_PARAMS[call.name]:
        if not isinstance(call.arguments.get(key), str):
            return f"{call.name} needs a string argument {key!r}"
    return None


def run_tool(
    call: ToolCall, workspace: Path, command_timeout: float, kb_dir: Path | None = None
) -> ToolResult:
    # kb_dir is the knowledge base folder, or None when memory is off
    error = check_arguments(call)
    if error:
        return ToolResult(f"Error: {error}", is_error=True)
    args = call.arguments
    try:
        if call.name == "read_file":
            output = read_file(workspace, args["path"])
        elif call.name == "write_file":
            output = write_file(workspace, args["path"], args["content"])
        elif call.name == "run_command":
            output = run_command(workspace, args["command"], command_timeout)
        elif call.name == "search_memory":
            if kb_dir is None:
                raise ToolError("memory is turned off, so search_memory isn't available")
            output = kb.search_memory(kb_dir, args["query"])
        else:  # finish is handled by the loop, this just echoes the summary
            output = args["summary"]
    except ToolError as e:
        return ToolResult(f"Error: {e}", is_error=True)
    return ToolResult(output)


def _resolve(workspace: Path, path: str) -> Path:
    try:
        return resolve_in_root(workspace, path)
    except ContextError as e:
        raise ToolError(str(e))


def read_file(workspace: Path, path: str) -> str:
    full = _resolve(workspace, path)
    if not full.is_file():
        raise ToolError(f"{path} does not exist or is not a file")
    try:
        text = full.read_text()
    except UnicodeDecodeError:
        raise ToolError(f"{path} is not a text file")
    if len(text) > MAX_FILE_CHARS:
        note = f"[cut: showing {MAX_FILE_CHARS} of {len(text)} characters]"
        return f"{text[:MAX_FILE_CHARS]}\n{note}"
    return text


def write_file(workspace: Path, path: str, content: str) -> str:
    full = _resolve(workspace, path)
    if full.is_dir():
        raise ToolError(f"{path} is a directory")
    # A small model stuck on a bug tends to resend the same file over and
    # over, so say plainly when a write didn't change anything.
    if full.is_file() and full.read_bytes() == content.encode():
        return f"No change: {path} already has exactly this content. Try a different fix."
    full.parent.mkdir(parents=True, exist_ok=True)
    full.write_text(content)
    return f"Wrote {len(content)} characters to {path}"


def run_command(workspace: Path, command: str, timeout: float) -> str:
    # Split like a shell would, but run without one: `pytest; rm -rf ~` is
    # just pytest with two odd arguments, not two commands.
    try:
        argv = shlex.split(command)
    except ValueError as e:
        raise ToolError(f"could not parse the command: {e}")
    if not argv:
        raise ToolError("empty command")

    try:
        result = subprocess.run(
            argv,
            cwd=workspace,
            env=command_env(workspace),
            shell=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,  # one stream, so the order of lines is kept
            text=True,
            errors="replace",
            timeout=timeout,
        )
    except FileNotFoundError:
        raise ToolError(f"command not found: {argv[0]}")
    except subprocess.TimeoutExpired:
        raise ToolError(f"command timed out after {timeout:g}s: {command}")

    output = result.stdout.strip()
    if len(output) > MAX_COMMAND_OUTPUT:
        note = f"[cut: showing the last {MAX_COMMAND_OUTPUT} characters]"
        output = f"{note}\n{output[-MAX_COMMAND_OUTPUT:]}"
    return f"exit code: {result.returncode}\n{output}"


@functools.cache
def empty_home() -> str:
    # One empty folder outside every workspace, made once per process. HOME
    # can't be the workspace itself: the agent could write a .gitconfig there
    # (core.pager, core.fsmonitor) that an allowed `git diff` would then run.
    return tempfile.mkdtemp(prefix="agent-home-")


def command_env(workspace: Path) -> dict[str, str]:
    # HOME is an empty folder, so ~/.ssh and friends aren't the user's, and
    # git skips the global and system config files entirely
    env = {key: os.environ[key] for key in ENV_ALLOWLIST if key in os.environ}
    env["HOME"] = empty_home()
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    return env


def list_files(workspace: Path, limit: int = 200) -> list[str]:
    # The repo's files, so the model knows what exists without having to
    # guess at shell commands. Hidden folders and caches are skipped.
    skip = {"__pycache__", "node_modules", "venv"}
    files = []
    for path in sorted(workspace.rglob("*")):
        rel = path.relative_to(workspace)
        if any(part.startswith(".") or part in skip for part in rel.parts):
            continue
        if path.is_file():
            files.append(rel.as_posix())
            if len(files) == limit:
                break
    return files


def short_args(call: ToolCall) -> str:
    # A one-line version of the arguments for progress lines. The approval
    # prompt shows the whole call instead.
    if not isinstance(call.arguments, dict):
        return repr(str(call.arguments)[:60])
    args = call.arguments
    if call.name == "write_file":
        content = args.get("content")
        size = f" ({len(content)} chars)" if isinstance(content, str) else ""
        return f"{args.get('path')}{size}"
    text = args.get("command") or args.get("path") or args.get("query") or args.get("summary")
    text = str(text or args)
    text = text.replace("\n", " ")
    return text if len(text) <= 80 else text[:77] + "..."
