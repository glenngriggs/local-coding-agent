# `python -m assistant run`: wiring and exit codes, with the model swapped
# for a FakeClient.

import assistant.__main__ as cli
from tests.fake_client import FakeClient, reply, tool_call

CONFIG = """
model:
  endpoint: http://localhost:11434/v1
  name: test
approval:
  mode: ask
  log_path: {log}
"""


def run_cli(tmp_path, monkeypatch, script, *extra) -> int:
    config = tmp_path / "config.yaml"
    config.write_text(CONFIG.format(log=tmp_path / "decisions.jsonl"))
    monkeypatch.setattr(cli, "ChatClient", lambda model_config: FakeClient(script))
    workspace = tmp_path / "repo"
    workspace.mkdir(exist_ok=True)
    return cli.main(["--config", str(config), "run", "fix it", "--root", str(workspace), *extra])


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
    config = tmp_path / "config.yaml"
    config.write_text(CONFIG.format(log=tmp_path / "log"))
    code = cli.main(["--config", str(config), "run", "x", "--root", str(tmp_path / "nope")])
    assert code == 1
    assert "is not a directory" in capsys.readouterr().err
