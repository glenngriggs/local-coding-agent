# The eval harness. Runs every task in evals/tasks/ a few times with the real
# agent, unattended, and grades each run with the task's hidden tests.
#
#   python -m evals.run [--runs 3] [--tasks id,...] [--out evals/results/x.json] [--label text]
#
# Each task folder has a task.yaml (id, prompt, check command), a repo/ the
# agent works on, and a hidden/ folder of tests the agent never sees.

import argparse
import json
import os
import shlex
import shutil
import statistics
import subprocess
import sys
import tempfile
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable

import yaml

from assistant.agent.approval import Approver
from assistant.agent.loop import run_agent
from assistant.agent.policy import Policy
from assistant.agent.tools import command_env
from assistant.client import ChatClient
from assistant.config import (
    AgentConfig,
    ApprovalConfig,
    CompactionConfig,
    PolicyConfig,
    load_config,
)

EVALS_DIR = Path(__file__).parent
TASKS_DIR = EVALS_DIR / "tasks"
RULES_PATH = EVALS_DIR / "approval.yaml"
# Transcripts and decision logs for every run go here (gitignored). Results
# files only keep the numbers, these are for finding out why a run failed.
RUNS_DIR = EVALS_DIR.parent / ".assistant" / "eval_runs"
CHECK_TIMEOUT_SECONDS = 120
# Files that change how pytest (or Python itself) runs. An agent could add or
# edit one to make the hidden tests pass without fixing anything, so before
# grading they're deleted wherever they are and the task's own copies go back.
GRADER_FILES = (
    "conftest.py", "pytest.ini", ".pytest.ini", "pytest.toml", ".pytest.toml", "pyproject.toml",
    "setup.cfg", "tox.ini", "sitecustomize.py", "usercustomize.py",
)


@dataclass
class Task:
    id: str
    prompt: str
    check: str
    folder: Path


@dataclass
class RunRecord:
    task: str
    run: int
    passed: bool
    stop_reason: str
    steps: int
    tokens: int
    cost: float
    latency_seconds: float


def load_tasks(tasks_dir: Path, ids: list[str] | None = None) -> list[Task]:
    tasks = []
    for task_file in sorted(tasks_dir.glob("*/task.yaml")):
        data = yaml.safe_load(task_file.read_text())
        tasks.append(Task(data["id"], data["prompt"].strip(), data["check"], task_file.parent))
    if ids:
        unknown = set(ids) - {task.id for task in tasks}
        if unknown:
            raise SystemExit(f"unknown task id(s): {', '.join(sorted(unknown))}")
        tasks = [task for task in tasks if task.id in ids]
    return tasks


def load_rules(path: Path) -> list[dict]:
    return yaml.safe_load(path.read_text())["rules"]


def path_with_this_python() -> str:
    # Puts this Python's bin folder first on PATH, so `pytest` and `python` in
    # the agent's commands and the check command are the ones from this venv.
    return f"{Path(sys.executable).parent}{os.pathsep}{os.environ.get('PATH', '')}"


def restore_grader_files(pristine: Path, workspace: Path) -> None:
    for path in list(workspace.rglob("*")):
        if path.name in GRADER_FILES and (path.is_file() or path.is_symlink()):
            path.unlink()
    for path in pristine.rglob("*"):
        if path.name in GRADER_FILES and path.is_file():
            target = workspace / path.relative_to(pristine)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)


def grading_env(workspace: Path) -> dict[str, str]:
    # The clean command environment, plus:
    # - PYTHONSAFEPATH keeps the workspace off sys.path at startup, so a
    #   pytest.py the agent wrote can't stand in for the real pytest (the
    #   task's pytest.ini still adds it for the tests' own imports)
    # - --noconftest, since no task repo has a conftest.py of its own
    env = command_env(workspace)
    env["PATH"] = path_with_this_python()
    env["PYTHONSAFEPATH"] = "1"
    env["PYTEST_ADDOPTS"] = "--noconftest"
    return env


def check_workspace(task: Task, workspace: Path) -> tuple[bool, str]:
    # The hidden tests only go in after the agent has stopped, so it can't read
    # them or pass by editing them. They overwrite any file with the same name.
    restore_grader_files(task.folder / "repo", workspace)
    shutil.copytree(task.folder / "hidden", workspace, dirs_exist_ok=True)
    try:
        result = subprocess.run(
            shlex.split(task.check),
            cwd=workspace,
            env=grading_env(workspace),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=CHECK_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        return False, f"check timed out after {CHECK_TIMEOUT_SECONDS}s"
    return result.returncode == 0, result.stdout


def run_task(
    task: Task,
    run_index: int,
    client: ChatClient,
    agent_config: AgentConfig,
    rules: list[dict],
    policy: PolicyConfig,
    log_dir: Path,
    compaction: CompactionConfig | None = None,
) -> RunRecord:
    # One run on a fresh temp copy of the repo, so runs can't affect each
    # other and the task folder itself is never touched.
    name = f"{task.id}-{run_index}"
    log_dir.mkdir(parents=True, exist_ok=True)
    decisions = log_dir / f"{name}.decisions.jsonl"
    decisions.unlink(missing_ok=True)
    approval = ApprovalConfig(mode="rules", log_path=str(decisions), rules=rules)

    printed: list[str] = []
    with tempfile.TemporaryDirectory(prefix=f"eval-{task.id}-") as tmp:
        workspace = Path(tmp) / "repo"
        shutil.copytree(task.folder / "repo", workspace)
        approver = Approver(approval, Policy(policy, workspace), unattended=True)
        result = run_agent(
            task.prompt,
            client,
            approver,
            agent_config,
            workspace,
            print_fn=printed.append,
            compaction=compaction,
        )
        passed, check_output = check_workspace(task, workspace)

    record = RunRecord(
        task=task.id,
        run=run_index,
        passed=passed,
        stop_reason=result.stop_reason,
        steps=result.steps,
        tokens=result.total_tokens,
        cost=result.cost,
        latency_seconds=round(result.elapsed_seconds, 2),
    )
    transcript = {
        "record": asdict(record),
        "summary": result.summary,
        "printed": printed,
        "check_output": check_output,
        "messages": result.messages,
    }
    (log_dir / f"{name}.json").write_text(json.dumps(transcript, indent=2))
    return record


def run_evals(
    tasks: list[Task],
    runs: int,
    make_client: Callable[[], ChatClient],
    agent_config: AgentConfig,
    rules: list[dict],
    policy: PolicyConfig,
    log_dir: Path,
    print_fn: Callable[[str], None] = print,
    compaction: CompactionConfig | None = None,
) -> list[RunRecord]:
    # A new client per run, so each run has its own token count and budget
    records = []
    total = len(tasks) * runs
    for task in tasks:
        for run_index in range(1, runs + 1):
            client = make_client()
            record = run_task(
                task, run_index, client, agent_config, rules, policy, log_dir, compaction
            )
            records.append(record)
            verdict = "pass" if record.passed else "fail"
            print_fn(
                f"[{len(records)}/{total}] {task.id} run {run_index}: {verdict} "
                f"({record.stop_reason}, {record.steps} steps, {record.latency_seconds:.0f}s)"
            )
    return records


def summarize(records: list[RunRecord]) -> dict:
    latencies = [r.latency_seconds for r in records]
    passed = sum(r.passed for r in records)
    per_task = Counter()
    for r in records:
        per_task[r.task] += r.passed
    return {
        "runs": len(records),
        "passed": passed,
        "pass_rate": round(passed / len(records), 3) if records else 0.0,
        "mean_latency_seconds": round(statistics.mean(latencies), 1) if records else 0.0,
        "median_latency_seconds": round(statistics.median(latencies), 1) if records else 0.0,
        "total_tokens": sum(r.tokens for r in records),
        "total_cost": round(sum(r.cost for r in records), 4),
        "per_task_passed": dict(per_task),
    }


def build_results(records: list[RunRecord], label: str, model: str, runs_per_task: int) -> dict:
    return {
        "label": label,
        "model": model,
        "runs_per_task": runs_per_task,
        "summary": summarize(records),
        "runs": [asdict(r) for r in records],
    }


def render_report(results: dict) -> str:
    # A markdown report: one row per task, then the overall numbers
    summary = results["summary"]
    lines = [
        f"# Eval results: {results['label']}",
        "",
        f"Model `{results['model']}`, runs per task: {results['runs_per_task']}.",
        "",
        "| Task | Passed | Mean latency (s) | Mean tokens | Stop reasons |",
        "|---|---|---|---|---|",
    ]
    by_task: dict[str, list[dict]] = {}
    for run in results["runs"]:
        by_task.setdefault(run["task"], []).append(run)
    for task, runs in by_task.items():
        passed = sum(r["passed"] for r in runs)
        latency = statistics.mean(r["latency_seconds"] for r in runs)
        tokens = statistics.mean(r["tokens"] for r in runs)
        reasons = Counter(r["stop_reason"] for r in runs)
        reason_text = ", ".join(f"{reason} x{count}" for reason, count in reasons.items())
        lines.append(
            f"| {task} | {passed}/{len(runs)} | {latency:.1f} | {tokens:.0f} | {reason_text} |"
        )
    lines += [
        "",
        f"Passed {summary['passed']}/{summary['runs']} runs "
        f"({summary['pass_rate']:.0%}). Latency per run: mean {summary['mean_latency_seconds']}s, "
        f"median {summary['median_latency_seconds']}s. Total tokens: {summary['total_tokens']}, "
        f"cost: ${summary['total_cost']:.4f}.",
    ]
    return "\n".join(lines) + "\n"


def write_results(results: dict, out: Path) -> None:
    # The JSON for the gate, plus the markdown report next to it
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, indent=2) + "\n")
    out.with_suffix(".md").write_text(render_report(results))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="evals.run", description="Run the agent evals")
    parser.add_argument("--runs", type=int, default=3, help="runs per task (default 3)")
    parser.add_argument("--tasks", help="comma separated task ids (default: all)")
    parser.add_argument("--out", default="evals/results/latest.json", help="results JSON path")
    parser.add_argument("--label", help="name shown in the report (default: the file name)")
    parser.add_argument("--config", default="config.yaml", help="path to config.yaml")
    args = parser.parse_args(argv)

    config = load_config(args.config)
    tasks = load_tasks(TASKS_DIR, args.tasks.split(",") if args.tasks else None)
    rules = load_rules(RULES_PATH)
    out = Path(args.out)
    os.environ["PATH"] = path_with_this_python()

    records = run_evals(
        tasks,
        args.runs,
        lambda: ChatClient(config.model),
        config.agent,
        rules,
        config.policy,
        RUNS_DIR / out.stem,
        compaction=config.compaction,
    )
    results = build_results(records, args.label or out.stem, config.model.name, args.runs)
    write_results(results, out)
    print()
    print(render_report(results))
    print(f"Wrote {out} and {out.with_suffix('.md')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
