# Shared setup for the pair-mode tests: a scripted session and a tiny git repo.

import subprocess
from pathlib import Path

from assistant.pair.repl import PairSession
from tests.fake_client import FakeClient, reply


class Terminal:
    # Plays the user at the keyboard. `answers` are returned to input_fn in
    # order; everything printed is collected in `output`.
    def __init__(self, answers: list[str] | None = None):
        self.answers = list(answers or [])
        self.output: list[str] = []

    def input(self, prompt: str) -> str:
        if not self.answers:
            raise EOFError
        return self.answers.pop(0)

    def print(self, text: str = "") -> None:
        self.output.append(str(text))

    @property
    def text(self) -> str:
        return "\n".join(self.output)


def make_session(
    root: Path,
    replies: list[str] | None = None,
    answers: list[str] | None = None,
    test_command: str = "true",
) -> tuple[PairSession, FakeClient, Terminal]:
    client = FakeClient([reply(text) for text in replies or []])
    terminal = Terminal(answers)
    session = PairSession(client, root, test_command, terminal.input, terminal.print)
    return session, client, terminal


def git(root: Path, *args: str) -> str:
    # Pass the identity on the command line so tests don't need a global git config
    command = ["git", "-c", "user.name=test", "-c", "user.email=test@example.com", *args]
    result = subprocess.run(command, cwd=root, capture_output=True, text=True, check=True)
    return result.stdout


def make_repo(root: Path, files: dict[str, str]) -> Path:
    # A git repo with these files committed
    git(root, "init", "-q")
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "initial")
    return root


def edit_block(path: str, search: str, replace: str) -> str:
    return f"{path}\n<<<<<<< SEARCH\n{search}=======\n{replace}>>>>>>> REPLACE\n"
