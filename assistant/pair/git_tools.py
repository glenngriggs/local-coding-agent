# The little bit of git that /commit needs: get the diff and make the commit.

import subprocess
from pathlib import Path


class GitError(Exception):
    pass


def run_git(root: Path, *args: str) -> str:
    result = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True)
    if result.returncode != 0:
        raise GitError(result.stderr.strip() or f"git {args[0]} failed")
    return result.stdout


def get_diff(root: Path) -> tuple[str, bool]:
    # Returns (diff, staged). Staged changes win if there are any, otherwise we
    # look at everything, including new files git isn't tracking yet.
    # Outside a repo `git diff` falls back to a confusing usage message, so
    # check first and get git's own "not a git repository" error instead
    run_git(root, "rev-parse", "--git-dir")
    staged = run_git(root, "diff", "--cached")
    if staged.strip():
        return staged, True

    diff = run_git(root, "diff")
    untracked = run_git(root, "ls-files", "--others", "--exclude-standard").splitlines()
    if untracked:
        diff += "\nNew untracked files:\n" + "\n".join(untracked) + "\n"
    return diff.strip(), False


def commit(root: Path, message: str, stage_all: bool) -> str:
    if stage_all:
        run_git(root, "add", "-A")
    return run_git(root, "commit", "-m", message).strip()
