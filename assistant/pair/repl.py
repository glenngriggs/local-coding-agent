# The pair-programmer REPL. Plain text is a question for the model, slash
# commands do everything else. Input and output go through input_fn and
# print_fn so tests can drive a session without a terminal.

import ast
import subprocess
from pathlib import Path
from typing import Callable

from assistant.client import BudgetExceeded, ChatClient, ClientError
from assistant.pair import edits, git_tools
from assistant.pair.context import ContextError, FileContext, resolve_in_root
from assistant.safe_text import escape_control

# Chat history is cut to the last 20 messages (10 exchanges) so long sessions
# don't grow the prompt forever. File contents aren't stored in it at all.
MAX_HISTORY = 20
# Only the tail of a failing test run goes to the model. That's where pytest
# puts the failures and the summary.
MAX_TEST_OUTPUT = 4000
MAX_DIFF = 8000

SYSTEM_PROMPT = """You are a pair programmer working in the user's git repository.
Answer clearly and briefly. Base your answers on the file contents you are given."""

EDIT_RULES = """To change files, reply with SEARCH/REPLACE blocks. Example that changes hello.py:

hello.py
<<<<<<< SEARCH
def greet():
    print("hi")
=======
def greet(name):
    print(f"hi {name}")
>>>>>>> REPLACE

Rules:
- Put the file path alone on the line before <<<<<<< SEARCH, relative to the repo root.
- SEARCH must be copied exactly from the current file, including indentation.
  Keep it short: the lines you change plus a line or two around them.
- To create a new file, leave the SEARCH section empty.
- Use one block per change. Don't add line numbers or anything else inside a block."""

COMMIT_PROMPT = """Write a git commit message for the diff below. Lines starting with - were
removed and lines starting with + were added. Describe what actually changed,
not what might have been wrong. One line, under 72 characters, imperative mood
(for example "Add a timeout to the upload helper"). Reply with only the message.

{diff}"""

HELP = """Commands:
  /add <paths...>       add files to the chat
  /drop <paths...>      remove files from the chat
  /ask <question>       ask about the code (plain text works too)
  /edit <instruction>   have the model change files, shown as a diff first
  /undo                 revert the last applied edit
  /explain <path[:symbol]>  explain a file, function, or class
  /test [command]       run the tests and offer a fix if they fail
  /commit               write a commit message from the diff and commit
  /help                 show this list
  /quit                 leave"""


class PairSession:
    def __init__(
        self,
        client: ChatClient,  # or anything with the same chat() method, like FakeClient
        root: Path,
        test_command: str,
        input_fn: Callable[[str], str] = input,
        print_fn: Callable[[str], None] = print,
    ):
        self.client = client
        self.root = root.resolve()
        self.test_command = test_command
        self.input_fn = input_fn
        self.raw_print = print_fn
        self.context = FileContext(self.root, warn=self.print_fn)
        self.history: list[dict] = []
        # Each entry is the backup from one applied edit, newest last
        self.undo_stack: list[list[tuple[Path, str | None]]] = []
        self.commands: dict[str, Callable[[str], None]] = {
            "add": self.cmd_add,
            "drop": self.cmd_drop,
            "ask": self.cmd_ask,
            "edit": self.cmd_edit,
            "undo": self.cmd_undo,
            "explain": self.cmd_explain,
            "test": self.cmd_test,
            "commit": self.cmd_commit,
            "help": self.cmd_help,
        }

    def run(self) -> None:
        self.print_fn(f"Pair mode in {self.root}. Type /help for commands.")
        while True:
            try:
                line = self.input_fn("> ")
            except (EOFError, KeyboardInterrupt):
                self.print_fn("")
                return
            if not self.handle(line):
                return

    def print_fn(self, text: str = "") -> None:
        # Everything shown goes through escape_control. Model replies, diffs,
        # file names and test output can hold terminal escape codes that would
        # hide or rewrite what the user is about to say yes to.
        self.raw_print(escape_control(str(text)))

    def handle(self, line: str) -> bool:
        # Runs one line of input. Returns False when the user wants to quit.
        line = line.strip()
        if not line:
            return True
        if line.startswith("/"):
            name, _, arg = line[1:].partition(" ")
        else:
            name, arg = "ask", line
        if name == "quit":
            return False

        command = self.commands.get(name)
        if command is None:
            self.print_fn(f"Unknown command /{name}. Type /help for the list.")
            return True
        try:
            command(arg.strip())
        except (ClientError, BudgetExceeded, git_tools.GitError) as e:
            self.print_fn(f"error: {e}")
        return True

    # --- file context ---

    def cmd_add(self, arg: str) -> None:
        if not arg:
            self.print_fn("Usage: /add <paths...>")
        for path in arg.split():
            try:
                self.print_fn(self.context.add(path))
            except ContextError as e:
                self.print_fn(f"Can't add {path}: {e}")

    def cmd_drop(self, arg: str) -> None:
        if not arg:
            self.print_fn("Usage: /drop <paths...>")
        for path in arg.split():
            try:
                self.print_fn(self.context.drop(path))
            except ContextError as e:
                self.print_fn(f"Can't drop {path}: {e}")

    # --- talking to the model ---

    def chat(self, prompt: str, edit_mode: bool = False) -> str:
        # System prompt and file contents are rebuilt every turn, then the
        # recent history, then the new message. Only the prompt and the reply
        # are kept in history.
        system = SYSTEM_PROMPT
        if edit_mode:
            system += "\n\n" + EDIT_RULES
        files = self.context.build_message()
        if files:
            system += "\n\n" + files

        messages = [{"role": "system", "content": system}, *self.history]
        messages.append({"role": "user", "content": prompt})
        reply = self.client.chat(messages).content

        self.history.append({"role": "user", "content": prompt})
        self.history.append({"role": "assistant", "content": reply})
        self.history = self.history[-MAX_HISTORY:]
        return reply

    def cmd_ask(self, arg: str) -> None:
        if not arg:
            self.print_fn("Usage: /ask <question>")
            return
        self.print_fn(self.chat(arg))

    # --- edits ---

    def cmd_edit(self, arg: str) -> None:
        if not arg:
            self.print_fn("Usage: /edit <instruction>")
            return
        self.propose_edits(arg)

    def propose_edits(self, prompt: str) -> None:
        # Shared by /edit and /test: ask for blocks, show the diff, apply on y.
        reply = self.chat(prompt, edit_mode=True)
        self.print_fn(reply)
        changes = self.plan_with_retry(reply)
        if changes is None:
            return
        if not changes:
            self.print_fn("No edit blocks in the reply, nothing to apply.")
            return

        self.print_fn(edits.render_diff(changes))
        if not self.confirm("Apply these edits? [y/n] "):
            self.print_fn("Edits discarded.")
            return
        self.undo_stack.append(edits.apply_changes(changes))
        names = ", ".join(change.rel for change in changes)
        self.print_fn(f"Applied edits to {names}.")

    def plan_with_retry(self, reply: str) -> list[edits.FileChange] | None:
        # If the blocks don't parse or don't match, the model gets one more
        # try with the error. Returns None if that fails too.
        try:
            return edits.plan_changes(self.root, edits.parse_blocks(reply))
        except edits.EditError as e:
            self.print_fn(f"Edit failed: {e}\nAsking the model for a corrected edit...")
            error = e

        retry = (
            f"Your edit could not be applied: {error}\n"
            "Reply with corrected SEARCH/REPLACE blocks for the whole change."
        )
        reply = self.chat(retry, edit_mode=True)
        self.print_fn(reply)
        try:
            return edits.plan_changes(self.root, edits.parse_blocks(reply))
        except edits.EditError as e:
            self.print_fn(f"Edit failed again: {e}\nNo files were changed.")
            return None

    def cmd_undo(self, arg: str) -> None:
        if not self.undo_stack:
            self.print_fn("Nothing to undo.")
            return
        backup = self.undo_stack.pop()
        edits.restore(backup)
        names = ", ".join(path.relative_to(self.root).as_posix() for path, _ in backup)
        self.print_fn(f"Undid the last edit to {names}.")

    # --- explain ---

    def cmd_explain(self, arg: str) -> None:
        if not arg:
            self.print_fn("Usage: /explain <path> or /explain <path>:<function or class>")
            return
        path, _, symbol = arg.partition(":")
        try:
            full = resolve_in_root(self.root, path)
        except ContextError as e:
            self.print_fn(f"Can't explain {path}: {e}")
            return
        if not full.is_file():
            self.print_fn(f"Can't explain {path}: file not found")
            return

        # For Python files we send just the function or class. For anything
        # else the model gets the whole file and the name to look for.
        code = full.read_text()
        what = f"{symbol} in {path}" if symbol else path
        if symbol and full.suffix == ".py":
            code = find_symbol(code, symbol)
            if code is None:
                self.print_fn(f"No function or class named {symbol} in {path}")
                return
        prompt = f"Explain what {what} does, in plain language.\n\n```\n{code}\n```"
        self.print_fn(self.chat(prompt))

    # --- tests ---

    def cmd_test(self, arg: str) -> None:
        command = arg or self.test_command
        self.print_fn(f"Running: {command}")
        # shell=True so the command works the same as typing it in a terminal
        result = subprocess.run(
            command, shell=True, cwd=self.root, capture_output=True, text=True
        )
        output = (result.stdout + result.stderr).strip()
        self.print_fn(output)
        if result.returncode == 0:
            self.print_fn("Tests passed.")
            return

        self.print_fn(f"Tests failed (exit code {result.returncode}). Asking the model for a fix.")
        if not self.context.files:
            self.print_fn("Tip: /add the files involved so the model can see and edit them.")
        prompt = (
            f"The test command `{command}` failed. Here is the end of the output:\n\n"
            f"```\n{output[-MAX_TEST_OUTPUT:]}\n```\n\n"
            "Fix the code so the tests pass."
        )
        self.propose_edits(prompt)

    # --- commit ---

    def cmd_commit(self, arg: str) -> None:
        diff, staged = git_tools.get_diff(self.root)
        if not diff:
            self.print_fn("No changes to commit.")
            return

        # A one-off request, so it doesn't use or add to the chat history
        prompt = COMMIT_PROMPT.format(diff=diff[:MAX_DIFF])
        reply = self.client.chat([{"role": "user", "content": prompt}]).content
        # Escaped here too, so the message that gets committed is exactly
        # the one shown
        message = escape_control(clean_commit_message(reply))
        if not message:
            self.print_fn("The model didn't return a commit message.")
            return

        paths = git_tools.files_to_commit(self.root, staged)
        what = "staged files" if staged else "files"
        self.print_fn(f"Commit message: {message}")
        self.print_fn(f"These {what} will be committed:")
        for path in paths:
            self.print_fn(f"  {path}")
        if not self.confirm("Commit them with this message? [y/n] "):
            self.print_fn("Not committed.")
            return
        # Staged changes go in as they are; otherwise only the files listed
        self.print_fn(git_tools.commit(self.root, message, [] if staged else paths))

    def cmd_help(self, arg: str) -> None:
        self.print_fn(HELP)

    def confirm(self, question: str) -> bool:
        try:
            answer = self.input_fn(question)
        except (EOFError, KeyboardInterrupt):
            return False
        return answer.strip().lower() in ("y", "yes")


def find_symbol(source: str, name: str) -> str | None:
    # Finds the first function or class with this name, nested ones included,
    # and returns its source with any decorators.
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return None
    lines = source.splitlines()
    for node in ast.walk(tree):
        is_def = isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        if is_def and node.name == name:
            start = min([node.lineno] + [d.lineno for d in node.decorator_list])
            return "\n".join(lines[start - 1 : node.end_lineno])
    return None


def clean_commit_message(reply: str) -> str:
    # Models sometimes wrap the message in quotes or a code fence; keep the
    # first real line.
    for line in reply.splitlines():
        if line.strip().startswith("```"):
            continue
        line = line.strip().strip("`\"'").strip()
        if line:
            return line
    return ""
