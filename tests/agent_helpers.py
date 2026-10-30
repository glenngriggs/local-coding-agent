# Shared setup for the agent tests: an approver that logs into tmp_path and a
# helper that runs the loop against a FakeClient script.

from pathlib import Path

from assistant.agent.approval import Approver
from assistant.agent.loop import RunResult, run_agent
from assistant.config import AgentConfig, ApprovalConfig
from tests.fake_client import FakeClient


def make_approver(
    tmp_path: Path,
    mode: str = "auto",
    rules: list[dict] | None = None,
    unattended: bool = False,
    answers: list[str] | None = None,
) -> Approver:
    # `answers` are what the human types at each approval prompt
    answers = list(answers or [])

    def fake_input(prompt: str) -> str:
        if not answers:
            raise EOFError
        return answers.pop(0)

    log_path = str(tmp_path / "decisions.jsonl")
    config = ApprovalConfig(mode=mode, log_path=log_path, rules=rules or [])
    return Approver(config, unattended=unattended, input_fn=fake_input, print_fn=lambda text: None)


def run(
    tmp_path: Path,
    script: list,
    approver: Approver | None = None,
    **limits,
) -> tuple[RunResult, FakeClient, list[str]]:
    # Runs the agent in tmp_path/repo with the given AgentConfig limits
    workspace = tmp_path / "repo"
    workspace.mkdir(exist_ok=True)
    client = FakeClient(script)
    printed: list[str] = []
    result = run_agent(
        "do the task",
        client,
        approver or make_approver(tmp_path),
        AgentConfig(**limits),
        workspace,
        print_fn=printed.append,
    )
    return result, client, printed
