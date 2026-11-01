# /commit: commit message from git diff, committed only after a yes.

import pytest

from assistant.pair.git_tools import files_to_commit, get_diff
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


def test_commit_lists_the_files_first(repo):
    (repo / "app.py").write_text("x = 2\n")
    (repo / "new dir").mkdir()
    (repo / "new dir" / "it's new.py").write_text("y = 1\n")
    session, _, terminal = make_session(repo, replies=["Bump x"], answers=["y"])

    session.handle("/commit")

    listing = terminal.output.index("These files will be committed:")
    assert terminal.output[listing + 1 : listing + 3] == ["  app.py", "  new dir/it's new.py"]
    assert git(repo, "status", "--porcelain") == ""


def test_commit_only_stages_the_files_that_were_shown(repo):
    # A file that shows up while the user is reading the prompt stays out
    (repo / "app.py").write_text("x = 2\n")
    session, _, terminal = make_session(repo, replies=["Bump x"])

    def answer(prompt: str) -> str:
        (repo / "late.py").write_text("sneaky = True\n")
        return "y"

    session.input_fn = answer
    session.handle("/commit")

    assert git(repo, "show", "--name-only", "--format=", "HEAD").split() == ["app.py"]
    assert git(repo, "status", "--porcelain").strip() == "?? late.py"


def test_commit_lists_staged_files_when_some_are_staged(repo):
    (repo / "app.py").write_text("x = 2\n")
    (repo / "README.md").write_text("changed\n")
    git(repo, "add", "app.py")
    session, _, terminal = make_session(repo, replies=["Bump x"], answers=["y"])
    session.handle("/commit")
    listing = terminal.output.index("These staged files will be committed:")
    assert terminal.output[listing + 1] == "  app.py"
    assert "  README.md" not in terminal.output


def test_glob_like_file_names_are_taken_literally(repo):
    # Deleting a file called "*.py": staging that name as a pattern would
    # also pick up late.py, which the user was never shown
    (repo / "*.py").write_text("odd = 1\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "odd file")
    (repo / "*.py").unlink()
    assert files_to_commit(repo, staged=False) == ["*.py"]
    session, _, _ = make_session(repo, replies=["Remove the odd file"])

    def answer(prompt: str) -> str:
        (repo / "late.py").write_text("sneaky = True\n")
        return "y"

    session.input_fn = answer
    session.handle("/commit")

    assert git(repo, "show", "--name-only", "--format=", "HEAD").split() == ["*.py"]
    assert git(repo, "status", "--porcelain").strip() == "?? late.py"


def test_commit_message_control_characters_are_escaped(repo):
    # What gets committed is exactly what the user saw
    (repo / "app.py").write_text("x = 2\n")
    session, _, terminal = make_session(repo, replies=["Bump x\x1b[8m hidden"], answers=["y"])
    session.handle("/commit")
    assert "\x1b" not in terminal.text
    assert last_commit_message(repo) == "Bump x\\x1b[8m hidden"
