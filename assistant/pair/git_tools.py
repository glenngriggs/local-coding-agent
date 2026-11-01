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


def files_to_commit(root: Path, staged: bool) -> list[str]:
    # The exact files the commit will include, so the user sees them before
    # saying yes. -z keeps odd file names (spaces, quotes) as they are.
    if staged:
        output = run_git(root, "diff", "--cached", "--name-only", "-z")
        return [path for path in output.split("\0") if path]
    output = run_git(root, "status", "--porcelain", "-z", "--untracked-files=all")
    # Each entry is "XY path". Nothing is staged here, so there are no renames
    # (the only entries that carry a second path).
    return [entry[3:] for entry in output.split("\0") if entry]


def commit(root: Path, message: str, paths: list[str]) -> str:
    # Stages only the files the user was shown, never a blanket `add -A`.
    # An empty list means the staged changes go in as they are. Literal
    # pathspecs, so a file called "*" is just that file and not a glob.
    if paths:
        run_git(root, "--literal-pathspecs", "add", "--", *paths)
    return run_git(root, "commit", "-m", message).strip()
