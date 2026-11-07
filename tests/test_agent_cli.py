# `python -m assistant run` and `sessions`: wiring, exit codes, saving and
# resuming sessions, with the model swapped for a FakeClient.

import pytest

import assistant.__main__ as cli
from assistant.agent import sessions
from tests.fake_client import FakeClient, reply, tool_call

CONFIG = """
model:
  endpoint: http://localhost:11434/v1
  name: test
approval:
  mode: ask
  log_path: {log}
sessions:
  dir: {sessions}
"""


def write_config(tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text(CONFIG.format(log=tmp_path / "decisions.jsonl", sessions=tmp_path / "s"))
    return config


def run_cli(tmp_path, monkeypatch, script, *extra, task="fix it") -> int:
    config = write_config(tmp_path)
    monkeypatch.setattr(cli, "ChatClient", lambda model_config: FakeClient(script))
    workspace = tmp_path / "repo"
    workspace.mkdir(exist_ok=True)
    args = ["run", task] if task else ["run"]
    return cli.main(["--config", str(config), *args, "--root", str(workspace), *extra])


def saved(tmp_path) -> list[sessions.Session]:
    return sessions.list_sessions(tmp_path / "s")


def test_finished_run_exits_zero(tmp_path, monkeypatch, capsys):
    write = tool_call("write_file", {"path": "a.py", "content": "x = 1\n"})
    finish = tool_call("finish", {"summary": "wrote a.py"})
    script = [reply(tool_calls=[write]), reply(tool_calls=[finish])]

    code = run_cli(tmp_path, monkeypatch, script, "--mode", "auto")

    out = capsys.readouterr().out
    assert code == 0
    assert "[1] write_file a.py (6 chars) -> allow (auto mode" in out
    assert "Stopped: finished after 2 steps" in out
    assert "Summary: wrote a.py" in out


def test_unfinished_run_exits_one(tmp_path, monkeypatch, capsys):
    # ask mode + --unattended denies everything, so the errors pile up
    calls = [reply(tool_calls=[tool_call("read_file", {"path": f"{i}.py"})]) for i in range(3)]
    code = run_cli(tmp_path, monkeypatch, calls, "--unattended")
    assert code == 1
    assert "Stopped: too_many_errors" in capsys.readouterr().out


def test_missing_root(tmp_path, capsys):
    config = write_config(tmp_path)
    code = cli.main(["--config", str(config), "run", "x", "--root", str(tmp_path / "nope")])
    assert code == 1
    assert "is not a directory" in capsys.readouterr().err


# --- sessions ---


def finish(summary: str = "done"):
    return reply(tool_calls=[tool_call("finish", {"summary": summary})])


def test_run_saves_a_session(tmp_path, monkeypatch, capsys):
    write = tool_call("write_file", {"path": "a.py", "content": "x = 1\n"})
    run_cli(tmp_path, monkeypatch, [reply(tool_calls=[write]), finish()], "--mode", "auto")

    (session,) = saved(tmp_path)
    assert session.task == "fix it"
    assert session.workspace == str((tmp_path / "repo").resolve())
    assert (session.stop_reason, session.steps, session.tokens) == ("finished", 2, 40)
    assert session.messages[0]["role"] == "system"
    assert f"Session {session.id}" in capsys.readouterr().out


def test_session_is_saved_after_every_step(tmp_path, monkeypatch):
    # The process crashes on step 3; steps 1 and 2 are already on disk
    read = reply(tool_calls=[tool_call("read_file", {"path": "a.py"})])
    ls = reply(tool_calls=[tool_call("run_command", {"command": "ls"})])
    with pytest.raises(RuntimeError):
        run_cli(tmp_path, monkeypatch, [read, ls, RuntimeError("crash")], "--mode", "auto")
    (session,) = saved(tmp_path)
    assert (session.stop_reason, session.steps) == ("running", 2)
    assert [m["role"] for m in session.messages][-2:] == ["assistant", "tool"]


def test_resume_continues_an_unfinished_session(tmp_path, monkeypatch, capsys):
    # The first run is denied everything and gives up, the second one finishes
    calls = [reply(tool_calls=[tool_call("read_file", {"path": f"{i}.py"})]) for i in range(3)]
    assert run_cli(tmp_path, monkeypatch, calls, "--unattended") == 1
    (first,) = saved(tmp_path)
    assert first.stop_reason == "too_many_errors"
    assert f"run --resume {first.id}" in capsys.readouterr().out

    resume = ["--mode", "auto", "--resume", first.id]
    code = run_cli(tmp_path, monkeypatch, [finish("all done")], *resume, task=None)

    assert code == 0
    (session,) = saved(tmp_path)
    assert session.id == first.id
    assert (session.stop_reason, session.steps) == ("finished", 4)
    resumed_note = [m for m in session.messages if m["role"] == "user"][-1]["content"]
    assert "stopped (too_many_errors)" in resumed_note


def test_finished_session_cannot_be_resumed(tmp_path, monkeypatch, capsys):
    run_cli(tmp_path, monkeypatch, [finish()], "--mode", "auto")
    (session,) = saved(tmp_path)
    code = run_cli(tmp_path, monkeypatch, [], "--resume", session.id, task=None)
    assert code == 1
    assert "already finished" in capsys.readouterr().err


def test_unknown_session_and_missing_task(tmp_path, monkeypatch, capsys):
    assert run_cli(tmp_path, monkeypatch, [], "--resume", "nope", task=None) == 1
    assert "no session 'nope'" in capsys.readouterr().err
    assert run_cli(tmp_path, monkeypatch, [], task=None) == 1
    assert "give a task" in capsys.readouterr().err


def test_sessions_command_lists_them(tmp_path, monkeypatch, capsys):
    config = write_config(tmp_path)
    cli.main(["--config", str(config), "sessions"])
    assert "No sessions" in capsys.readouterr().out

    run_cli(tmp_path, monkeypatch, [finish()], "--mode", "auto", task="add a \x1b[2J flag")
    capsys.readouterr()
    cli.main(["--config", str(config), "sessions"])
    out = capsys.readouterr().out
    assert "finished" in out and "1 steps" in out
    assert "add a \\x1b[2J flag" in out
