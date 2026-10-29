# /commit: commit message from git diff, committed only after a yes.

import pytest

from assistant.pair.git_tools import get_diff
from assistant.pair.repl import clean_commit_message
from tests.pair_helpers import git, make_repo, make_session


@pytest.fixture
def repo(tmp_path, monkeypatch):
    # The session runs plain `git commit`, so give it an identity through the
    # environment instead of relying on a global git config
    for key in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"):
        monkeypatch.setenv(key, "test")
    for key in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
        monkeypatch.setenv(key, "test@example.com")
    return make_repo(tmp_path, {"app.py": "x = 1\n", "README.md": "hi\n"})


def last_commit_message(root) -> str:
    return git(root, "log", "-1", "--format=%s").strip()


def test_commit_all_changes_when_nothing_is_staged(repo):
    (repo / "app.py").write_text("x = 2\n")
    (repo / "new.py").write_text("y = 1\n")
    session, client, terminal = make_session(repo, replies=["Bump x and add new.py"], answers=["y"])

    session.handle("/commit")

    prompt = client.calls[0]["messages"][-1]["content"]
    assert "+x = 2" in prompt
    assert "new.py" in prompt  # untracked files are listed
    assert "Commit message: Bump x and add new.py" in terminal.text
    assert last_commit_message(repo) == "Bump x and add new.py"
    assert git(repo, "status", "--porcelain") == ""  # everything went in


def test_commit_only_staged_changes(repo):
    (repo / "app.py").write_text("x = 2\n")
    (repo / "README.md").write_text("changed\n")
    git(repo, "add", "app.py")
    session, client, _ = make_session(repo, replies=["Bump x"], answers=["y"])

    session.handle("/commit")

    assert "README" not in client.calls[0]["messages"][-1]["content"]
    assert last_commit_message(repo) == "Bump x"
    assert git(repo, "status", "--porcelain").strip() == "M README.md"


def test_commit_declined_does_nothing(repo):
    (repo / "app.py").write_text("x = 2\n")
    session, _, terminal = make_session(repo, replies=["Bump x"], answers=["n"])

    session.handle("/commit")

    assert last_commit_message(repo) == "initial"
    assert git(repo, "status", "--porcelain").strip() == "M app.py"  # still unstaged
    assert "Not committed." in terminal.text


def test_commit_with_no_changes(repo):
    session, client, terminal = make_session(repo)
    session.handle("/commit")
    assert client.calls == []
    assert "No changes to commit." in terminal.text


def test_commit_outside_a_git_repo(tmp_path):
    session, client, terminal = make_session(tmp_path)
    session.handle("/commit")
    assert client.calls == []
    assert "error:" in terminal.text and "not a git repository" in terminal.text


def test_get_diff_prefers_staged(repo):
    (repo / "app.py").write_text("x = 2\n")
    assert get_diff(repo)[1] is False
    git(repo, "add", "app.py")
    diff, staged = get_diff(repo)
    assert staged is True and "+x = 2" in diff


def test_clean_commit_message():
    assert clean_commit_message('"Fix the total"') == "Fix the total"
    assert clean_commit_message("```\nFix the total\n```") == "Fix the total"
    assert clean_commit_message("\n\n`Add tests`\nmore text") == "Add tests"
    assert clean_commit_message("   ") == ""
