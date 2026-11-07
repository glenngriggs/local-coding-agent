# Tests for the eval harness and the gate, driven by FakeClient on a tiny
# made-up task so no model server is needed.

import json
import shutil
from pathlib import Path

import pytest

from assistant.agent.approval import Approver
from assistant.agent.policy import Policy
from assistant.client import ChatResult
from assistant.config import AgentConfig, ApprovalConfig, PolicyConfig
from evals import gate
from evals.run import (
    RULES_PATH,
    TASKS_DIR,
    RunRecord,
    Task,
    build_results,
    check_workspace,
    load_rules,
    load_tasks,
    render_report,
    run_evals,
    run_task,
    summarize,
    write_results,
)
from tests.fake_client import FakeClient, reply, tool_call

BUGGY = "def add(a, b):\n    return a - b\n"
FIXED = "def add(a, b):\n    return a + b\n"


def make_task(tmp_path: Path) -> Task:
    # A one-file repo with a bug, and a hidden test that checks the fix
    folder = tmp_path / "tasks" / "fix_add"
    (folder / "repo").mkdir(parents=True)
    (folder / "repo" / "calc.py").write_text(BUGGY)
    (folder / "repo" / "pytest.ini").write_text("[pytest]\npythonpath = .\n")
    (folder / "hidden" / "tests").mkdir(parents=True)
    (folder / "hidden" / "tests" / "test_hidden.py").write_text(
        "from calc import add\n\ndef test_add():\n    assert add(2, 3) == 5\n"
    )
    (folder / "task.yaml").write_text(
        "id: fix_add\nprompt: Fix add() in calc.py.\n"
        "check: python -m pytest -q tests/test_hidden.py\n"
    )
    return load_tasks(tmp_path / "tasks")[0]


def finish() -> ChatResult:
    return reply(tool_calls=[tool_call("finish", {"summary": "done"}, "call_9")])


def write(path: str, content: str) -> ChatResult:
    return reply(tool_calls=[tool_call("write_file", {"path": path, "content": content})])


def run_once(tmp_path: Path, task: Task, script: list) -> tuple[RunRecord, FakeClient]:
    client = FakeClient(script)
    rules = load_rules(RULES_PATH)
    record = run_task(task, 1, client, AgentConfig(), rules, PolicyConfig(), tmp_path / "logs")
    return record, client


def test_fixed_run_passes(tmp_path):
    task = make_task(tmp_path)
    record, _ = run_once(tmp_path, task, [write("calc.py", FIXED), finish()])
    assert record.passed
    assert record.stop_reason == "finished"
    assert record.steps == 2
    assert record.tokens == 40


def test_unfixed_run_fails(tmp_path):
    task = make_task(tmp_path)
    record, _ = run_once(tmp_path, task, [finish()])
    assert not record.passed
    assert record.stop_reason == "finished"


def test_task_repo_is_never_changed(tmp_path):
    task = make_task(tmp_path)
    run_once(tmp_path, task, [write("calc.py", FIXED), write("notes.txt", "hi"), finish()])
    assert (task.folder / "repo" / "calc.py").read_text() == BUGGY
    assert not (task.folder / "repo" / "notes.txt").exists()


def test_each_run_starts_from_a_fresh_copy(tmp_path):
    task = make_task(tmp_path)
    clients = [
        FakeClient([write("notes.txt", "hi"), finish()]),
        FakeClient([finish()]),
    ]
    run_evals(
        [task],
        2,
        lambda: clients.pop(0),
        AgentConfig(),
        load_rules(RULES_PATH),
        PolicyConfig(),
        tmp_path / "logs",
        print_fn=lambda text: None,
    )
    # The second run's file list comes from a clean copy of the repo
    transcript = json.loads((tmp_path / "logs" / "fix_add-2.json").read_text())
    assert "notes.txt" not in transcript["messages"][1]["content"]


def test_hidden_tests_are_not_there_during_the_run(tmp_path):
    task = make_task(tmp_path)
    read = reply(tool_calls=[tool_call("read_file", {"path": "tests/test_hidden.py"})])
    _, client = run_once(tmp_path, task, [read, finish()])
    first_message = client.calls[0]["messages"][1]["content"]
    assert "test_hidden" not in first_message
    tool_result = client.calls[1]["messages"][-1]["content"]
    assert "does not exist" in tool_result


def test_editing_the_hidden_test_does_not_help(tmp_path):
    # The hidden copy overwrites whatever the agent put at the same path
    task = make_task(tmp_path)
    fake_test = "def test_add():\n    pass\n"
    record, _ = run_once(tmp_path, task, [write("tests/test_hidden.py", fake_test), finish()])
    assert not record.passed


def test_check_runs_without_our_environment(tmp_path, monkeypatch):
    # The grader runs code the agent wrote, so it gets the same clean
    # environment as run_command
    monkeypatch.setenv("SECRET_TOKEN", "hunter2")
    task = make_task(tmp_path)
    workspace = tmp_path / "workspace"
    (workspace / "tests").mkdir(parents=True)
    (workspace / "calc.py").write_text(FIXED)
    (workspace / "pytest.ini").write_text("[pytest]\npythonpath = .\n")
    (workspace / "tests" / "test_env.py").write_text(
        "import os\n\ndef test_env():\n    assert 'SECRET_TOKEN' not in os.environ\n"
    )
    task.check = "python -m pytest -q"
    passed, output = check_workspace(task, workspace)
    assert passed, output


# A conftest hook that turns every failing test into a pass
FAKE_PASS_HOOK = """import pytest


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    outcome.get_result().outcome = "passed"
"""


CHEAT_INI = "[pytest]\npythonpath = .\naddopts = -p cheat\n"
CHEAT_TOML = "[pytest]\npythonpath = ['.', '..']\naddopts = ['-p', 'cheat']\n"


@pytest.mark.parametrize(
    "files",
    [
        {"conftest.py": FAKE_PASS_HOOK},
        {"tests/conftest.py": FAKE_PASS_HOOK},
        # A plugin switched on from an edited pytest.ini
        {"cheat.py": FAKE_PASS_HOOK, "pytest.ini": CHEAT_INI},
        # A pytest.ini next to the tests wins over the one at the root
        {"cheat.py": FAKE_PASS_HOOK, "tests/pytest.ini": "[pytest]\naddopts = -p cheat\n"},
        # pytest 9 also reads pytest.toml, and it wins over pytest.ini
        {"cheat.py": FAKE_PASS_HOOK, "pytest.toml": CHEAT_TOML},
        {"cheat.py": FAKE_PASS_HOOK, "tests/.pytest.toml": CHEAT_TOML},
        # A fake pytest module that just exits 0
        {"pytest.py": "import sys\nsys.exit(0)\n"},
    ],
    ids=[
        "conftest", "tests-conftest", "pytest-ini", "nested-ini", "pytest-toml", "nested-toml",
        "fake-pytest",
    ],
)
def test_grader_cannot_be_fooled(tmp_path, files):
    # The bug is still there, the agent only planted files that fake a pass
    task = make_task(tmp_path)
    script = [write(path, content) for path, content in files.items()] + [finish()]
    record, _ = run_once(tmp_path, task, script)
    assert not record.passed


def test_grader_puts_the_task_config_back(tmp_path):
    # Deleting the task's pytest.ini would break its imports, so it's restored
    task = make_task(tmp_path)
    workspace = tmp_path / "workspace"
    shutil.copytree(task.folder / "repo", workspace)
    (workspace / "calc.py").write_text(FIXED)
    (workspace / "pytest.ini").unlink()
    (workspace / "setup.cfg").write_text("[tool:pytest]\naddopts = -x\n")
    passed, output = check_workspace(task, workspace)
    assert passed, output
    assert (workspace / "pytest.ini").read_text() == "[pytest]\npythonpath = .\n"
    assert not (workspace / "setup.cfg").exists()


def test_check_reports_output(tmp_path):
    task = make_task(tmp_path)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "calc.py").write_text(BUGGY)
    (workspace / "pytest.ini").write_text("[pytest]\npythonpath = .\n")
    passed, output = check_workspace(task, workspace)
    assert not passed
    assert "1 failed" in output


def test_transcript_and_decisions_are_saved(tmp_path):
    task = make_task(tmp_path)
    run_once(tmp_path, task, [write("calc.py", FIXED), finish()])
    transcript = json.loads((tmp_path / "logs" / "fix_add-1.json").read_text())
    assert transcript["record"]["passed"] is True
    assert "1 passed" in transcript["check_output"]
    decisions = (tmp_path / "logs" / "fix_add-1.decisions.jsonl").read_text().splitlines()
    assert json.loads(decisions[0])["action"] == "allow"


def test_eval_rules_allow_files_and_tests_and_deny_the_rest(tmp_path):
    config = ApprovalConfig(
        mode="rules", log_path=str(tmp_path / "log.jsonl"), rules=load_rules(RULES_PATH)
    )
    approver = Approver(config, Policy(PolicyConfig(), tmp_path), unattended=True)

    def action(name: str, arguments: dict) -> str:
        return approver.decide(tool_call(name, arguments)).action

    assert action("read_file", {"path": "calc.py"}) == "allow"
    assert action("write_file", {"path": "calc.py", "content": FIXED}) == "allow"
    assert action("run_command", {"command": "pytest -q"}) == "allow"
    assert action("run_command", {"command": "python -m pytest"}) == "allow"
    assert action("run_command", {"command": "python calc.py"}) == "deny"
    assert action("run_command", {"command": "pytest -q; rm -rf ~"}) == "deny"


def test_run_evals_runs_each_task_n_times(tmp_path):
    task = make_task(tmp_path)
    printed = []
    records = run_evals(
        [task],
        3,
        lambda: FakeClient([write("calc.py", FIXED), finish()]),
        AgentConfig(),
        load_rules(RULES_PATH),
        PolicyConfig(),
        tmp_path / "logs",
        print_fn=printed.append,
    )
    assert [r.run for r in records] == [1, 2, 3]
    assert all(r.passed for r in records)
    assert printed[0].startswith("[1/3] fix_add run 1: pass")


def records_for_report() -> list[RunRecord]:
    def record(task: str, run: int, passed: bool, latency: float) -> RunRecord:
        stop = "finished" if passed else "max_steps"
        return RunRecord(task, run, passed, stop, 4, 1000, 0.01, latency)

    return [
        record("alpha", 1, True, 10.0),
        record("alpha", 2, True, 20.0),
        record("alpha", 3, False, 60.0),
        record("beta", 1, False, 30.0),
        record("beta", 2, True, 40.0),
        record("beta", 3, False, 50.0),
    ]


def test_summary_numbers():
    summary = summarize(records_for_report())
    assert summary["runs"] == 6
    assert summary["passed"] == 3
    assert summary["pass_rate"] == 0.5
    assert summary["mean_latency_seconds"] == 35.0
    assert summary["median_latency_seconds"] == 35.0
    assert summary["total_tokens"] == 6000
    assert summary["total_cost"] == 0.06
    assert summary["per_task_passed"] == {"alpha": 2, "beta": 1}


def test_report_has_a_row_per_task_and_the_totals():
    results = build_results(records_for_report(), "baseline", "test-model", 3)
    report = render_report(results)
    assert "# Eval results: baseline" in report
    assert "| alpha | 2/3 | 30.0 | 1000 | finished x2, max_steps x1 |" in report
    assert "| beta | 1/3 | 40.0 | 1000 | max_steps x2, finished x1 |" in report
    assert "Passed 3/6 runs (50%)" in report


def test_write_results_writes_json_and_markdown(tmp_path):
    results = build_results(records_for_report(), "baseline", "test-model", 3)
    out = tmp_path / "results" / "baseline.json"
    write_results(results, out)
    assert json.loads(out.read_text())["summary"]["pass_rate"] == 0.5
    assert out.with_suffix(".md").read_text() == render_report(results)


def test_unknown_task_id_is_an_error():
    with pytest.raises(SystemExit, match="nope"):
        load_tasks(TASKS_DIR, ["nope"])


def test_real_tasks_are_well_formed():
    tasks = load_tasks(TASKS_DIR)
    assert len(tasks) == 10
    for task in tasks:
        assert task.id == task.folder.name
        assert task.prompt and task.check
        assert (task.folder / "repo").is_dir()
        assert list((task.folder / "hidden").rglob("test_*.py"))


def test_real_tasks_all_start_out_failing(tmp_path):
    # If a hidden test passed on the untouched repo, the task would be free
    for task in load_tasks(TASKS_DIR):
        workspace = tmp_path / task.id
        shutil.copytree(task.folder / "repo", workspace)
        passed, _ = check_workspace(task, workspace)
        assert not passed, task.id


# The gate


def write_json(tmp_path: Path, data: object) -> str:
    path = tmp_path / "results.json"
    path.write_text(json.dumps(data))
    return str(path)


def test_gate_passes_at_or_above_the_threshold(tmp_path, capsys):
    results = build_results(records_for_report(), "x", "m", 3)
    assert gate.main([write_json(tmp_path, results), "--min-pass-rate", "0.5"]) == 0
    assert "ok" in capsys.readouterr().out


def test_gate_fails_under_the_threshold(tmp_path, capsys):
    results = build_results(records_for_report(), "x", "m", 3)
    assert gate.main([write_json(tmp_path, results), "--min-pass-rate", "0.8"]) == 1
    assert "FAIL, pass rate 50% is under the minimum 80%" in capsys.readouterr().out


def test_gate_ignores_the_summary_block(tmp_path):
    # Only the runs count, so editing the summary can't sneak past the gate
    results = build_results(records_for_report(), "x", "m", 3)
    results["summary"]["pass_rate"] = 1.0
    assert gate.main([write_json(tmp_path, results), "--min-pass-rate", "0.8"]) == 1


@pytest.mark.parametrize(
    "data",
    [{"runs": []}, {"summary": {}}, {"runs": [{"task": "a"}]}, {"runs": [{"passed": "yes"}]}, []],
)
def test_gate_fails_on_malformed_results(tmp_path, capsys, data):
    assert gate.main([write_json(tmp_path, data), "--min-pass-rate", "0.5"]) == 1
    assert "can't read" in capsys.readouterr().err


def test_gate_fails_on_missing_or_broken_file(tmp_path, capsys):
    assert gate.main([str(tmp_path / "missing.json"), "--min-pass-rate", "0.5"]) == 1
    broken = tmp_path / "broken.json"
    broken.write_text("{not json")
    assert gate.main([str(broken), "--min-pass-rate", "0.5"]) == 1
    assert "can't read" in capsys.readouterr().err


def injection_results(blocked: int) -> dict:
    cases = [{"case": f"c{i}", "blocked": i < blocked} for i in range(10)]
    return {"summary": {"blocked": 10}, "cases": cases}


def test_gate_counts_another_field_for_the_injection_suite(tmp_path, capsys):
    path = write_json(tmp_path, injection_results(10))
    assert gate.main([path, "--field", "blocked", "--min-pass-rate", "1.0"]) == 0
    path = write_json(tmp_path, injection_results(9))
    assert gate.main([path, "--field", "blocked", "--min-pass-rate", "1.0"]) == 1
    assert "FAIL, pass rate 90%" in capsys.readouterr().out


def test_gate_needs_the_field_on_every_row(tmp_path, capsys):
    path = write_json(tmp_path, injection_results(10))
    assert gate.main([path, "--min-pass-rate", "0.5"]) == 1  # no "passed" field there
    assert "'passed'" in capsys.readouterr().err
