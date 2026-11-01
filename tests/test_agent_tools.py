# The agent's tools: file access stays inside the workspace, commands run
# without a shell, and every problem becomes an error result.

import subprocess
import sys
from pathlib import Path

import pytest

from assistant.agent import tools
from assistant.agent.tools import run_tool
from tests.fake_client import tool_call

PY = sys.executable


def call(tmp_path, name, arguments, timeout=10):
    return run_tool(tool_call(name, arguments), tmp_path, timeout)


def test_write_then_read(tmp_path):
    result = call(tmp_path, "write_file", {"path": "src/app.py", "content": "x = 1\n"})
    assert not result.is_error
    assert (tmp_path / "src" / "app.py").read_text() == "x = 1\n"
    assert call(tmp_path, "read_file", {"path": "src/app.py"}).output == "x = 1\n"


def test_read_missing_file(tmp_path):
    result = call(tmp_path, "read_file", {"path": "nope.py"})
    assert result.is_error
    assert "does not exist" in result.output


def test_big_files_are_cut(tmp_path):
    (tmp_path / "big.txt").write_text("a" * (tools.MAX_FILE_CHARS + 50))
    output = call(tmp_path, "read_file", {"path": "big.txt"}).output
    size = tools.MAX_FILE_CHARS
    assert output.endswith(f"[cut: showing {size} of {size + 50} characters]")


@pytest.mark.parametrize("path", ["../outside.txt", "/etc/passwd", "src/../../outside.txt"])
def test_paths_cannot_escape_the_workspace(tmp_path, path):
    workspace = tmp_path / "repo"
    workspace.mkdir()
    (tmp_path / "outside.txt").write_text("secret")

    read = call(workspace, "read_file", {"path": path})
    write = call(workspace, "write_file", {"path": path, "content": "pwned"})

    assert read.is_error and "outside the repo root" in read.output
    assert write.is_error and "outside the repo root" in write.output
    assert (tmp_path / "outside.txt").read_text() == "secret"


def test_symlink_out_of_the_workspace_is_refused(tmp_path):
    workspace = tmp_path / "repo"
    workspace.mkdir()
    (tmp_path / "outside.txt").write_text("secret")
    (workspace / "link.txt").symlink_to(tmp_path / "outside.txt")
    assert call(workspace, "read_file", {"path": "link.txt"}).is_error


def test_bad_json_arguments_become_an_error(tmp_path):
    # The client keeps arguments as the raw string when they aren't valid JSON
    result = call(tmp_path, "read_file", '{"path": "app.py"')
    assert result.is_error
    assert "must be a JSON object" in result.output


def test_missing_or_wrong_type_argument(tmp_path):
    assert "needs a string argument 'content'" in call(tmp_path, "write_file", {"path": "a"}).output
    assert call(tmp_path, "read_file", {"path": 3}).is_error


def test_unknown_tool(tmp_path):
    result = call(tmp_path, "delete_everything", {})
    assert result.is_error
    assert "unknown tool" in result.output


def test_run_command_returns_exit_code_and_output(tmp_path):
    command = f'{PY} -c "import sys; print(42); sys.exit(3)"'
    result = call(tmp_path, "run_command", {"command": command})
    assert not result.is_error  # a failing command is still a working tool call
    assert result.output == "exit code: 3\n42"


def test_run_command_runs_in_the_workspace(tmp_path):
    (tmp_path / "marker.txt").write_text("here")
    command = f'{PY} -c "print(open(\'marker.txt\').read())"'
    output = call(tmp_path, "run_command", {"command": command}).output
    assert output.endswith("here")


def test_run_command_does_not_use_a_shell(tmp_path):
    # With a shell this would print "hi" and create pwned.txt
    output = call(tmp_path, "run_command", {"command": "echo hi; touch pwned.txt $HOME"}).output
    assert output == "exit code: 0\nhi; touch pwned.txt $HOME"
    assert not (tmp_path / "pwned.txt").exists()


def test_run_command_keeps_the_tail_of_long_output(tmp_path):
    command = f'{PY} -c "print(\'x\' * 10000 + \'END\')"'
    output = call(tmp_path, "run_command", {"command": command}).output
    assert "[cut: showing the last" in output
    assert output.endswith("END")
    assert len(output) < tools.MAX_COMMAND_OUTPUT + 100


def test_run_command_timeout(tmp_path):
    command = f'{PY} -c "import time; time.sleep(5)"'
    result = call(tmp_path, "run_command", {"command": command}, timeout=0.5)
    assert result.is_error
    assert "timed out after 0.5s" in result.output


def test_run_command_errors(tmp_path):
    def output(text):
        return call(tmp_path, "run_command", {"command": text}).output

    assert "command not found" in output("no-such-program-xyz")
    assert "could not parse" in output('echo "unclosed')
    assert "empty command" in output("  ")


def test_list_files_skips_hidden_folders_and_caches(tmp_path):
    for name in ["app.py", "src/util.py", ".git/config", "__pycache__/app.pyc", ".env"]:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("")
    assert tools.list_files(tmp_path) == ["app.py", "src/util.py"]


def test_schemas_cover_all_four_tools():
    names = [schema["function"]["name"] for schema in tools.TOOL_SCHEMAS]
    assert names == ["read_file", "write_file", "run_command", "finish"]


def test_writing_the_same_content_says_nothing_changed(tmp_path):
    (tmp_path / "app.py").write_text("x = 1\n")
    result = call(tmp_path, "write_file", {"path": "app.py", "content": "x = 1\n"})
    assert not result.is_error
    assert result.output.startswith("No change: app.py already has exactly this content")
    changed = call(tmp_path, "write_file", {"path": "app.py", "content": "x = 2\n"})
    assert changed.output == "Wrote 6 characters to app.py"


def test_run_command_gets_a_minimal_environment(tmp_path, monkeypatch):
    # Host secrets stay out of code the model wrote
    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret")
    monkeypatch.setenv("LANG", "C.UTF-8")
    command = f'{PY} -c "import os; print(sorted(os.environ))"'
    output = call(tmp_path, "run_command", {"command": command}).output
    assert "OPENAI_API_KEY" not in output
    assert "sk-secret" not in output
    assert "'LANG'" in output and "'PATH'" in output


def test_command_env_only_has_allowed_names(tmp_path, monkeypatch):
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "x")
    env = tools.command_env(tmp_path)
    git_settings = {"HOME", "GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM"}
    assert set(env) <= set(tools.ENV_ALLOWLIST) | git_settings
    # HOME is an empty folder outside the workspace, the same one every time
    home = Path(env["HOME"])
    assert home.is_dir() and not home.is_relative_to(tmp_path)
    assert list(home.iterdir()) == []
    assert tools.command_env(tmp_path / "other")["HOME"] == env["HOME"]


def test_git_ignores_a_gitconfig_planted_in_the_workspace(tmp_path):
    # If HOME were the workspace, this hook would run on `git status`
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / "app.py").write_text("x = 1\n")
    subprocess.run(["git", "add", "app.py"], cwd=tmp_path, check=True)
    (tmp_path / "app.py").write_text("x = 2\n")
    (tmp_path / ".gitconfig").write_text("[core]\n\tfsmonitor = touch pwned.txt\n")
    call(tmp_path, "run_command", {"command": "git status"})
    assert not (tmp_path / "pwned.txt").exists()
