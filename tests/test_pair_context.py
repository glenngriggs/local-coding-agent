# /add and /drop: which files the model sees.

from assistant.pair.context import FileContext
from tests.pair_helpers import make_session


def test_add_and_drop(tmp_path):
    (tmp_path / "app.py").write_text("x = 1\n")
    (tmp_path / "util.py").write_text("y = 2\n")
    session, _, terminal = make_session(tmp_path)

    session.handle("/add app.py util.py")
    assert session.context.files == ["app.py", "util.py"]

    session.handle("/drop app.py")
    assert session.context.files == ["util.py"]
    assert "Added app.py" in terminal.text
    assert "Dropped app.py" in terminal.text


def test_adding_twice_keeps_one_copy(tmp_path):
    (tmp_path / "app.py").write_text("x = 1\n")
    session, _, terminal = make_session(tmp_path)
    session.handle("/add app.py")
    session.handle("/add ./app.py")
    assert session.context.files == ["app.py"]
    assert "already in the chat" in terminal.text


def test_add_outside_repo_is_refused(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (tmp_path / "secret.txt").write_text("hunter2")
    session, _, terminal = make_session(repo)

    session.handle("/add ../secret.txt")
    session.handle(f"/add {tmp_path / 'secret.txt'}")

    assert session.context.files == []
    assert terminal.text.count("outside the repo root") == 2


def test_add_missing_file(tmp_path):
    session, _, terminal = make_session(tmp_path)
    session.handle("/add nope.py")
    assert session.context.files == []
    assert "Can't add nope.py: nope.py does not exist" in terminal.text


def test_add_directory_is_refused(tmp_path):
    (tmp_path / "src").mkdir()
    session, _, terminal = make_session(tmp_path)
    session.handle("/add src")
    assert session.context.files == []
    assert "not a file" in terminal.text


def test_drop_file_not_in_chat(tmp_path):
    session, _, terminal = make_session(tmp_path)
    session.handle("/drop app.py")
    assert "app.py is not in the chat" in terminal.text


def test_files_are_read_fresh_each_turn(tmp_path):
    path = tmp_path / "app.py"
    path.write_text("version = 1\n")
    context = FileContext(tmp_path)
    context.add("app.py")
    assert "version = 1" in context.build_message()

    path.write_text("version = 2\n")
    assert "version = 2" in context.build_message()

    path.unlink()
    assert "no longer exists" in context.build_message()


def test_empty_context_builds_nothing(tmp_path):
    assert FileContext(tmp_path).build_message() == ""


def test_file_swapped_for_a_symlink_out_is_dropped(tmp_path):
    # Fine when added, but by the next turn it points outside the repo
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "app.py").write_text("x = 1\n")
    (tmp_path / "secret.txt").write_text("hunter2")
    warnings: list[str] = []
    context = FileContext(repo, warn=warnings.append)
    context.add("app.py")

    (repo / "app.py").unlink()
    (repo / "app.py").symlink_to(tmp_path / "secret.txt")

    assert "hunter2" not in context.build_message()
    assert context.files == []
    assert warnings == ["Dropped app.py from the chat: it now points outside the repo"]


def test_dropped_file_warning_reaches_the_terminal(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "app.py").write_text("x = 1\n")
    (tmp_path / "secret.txt").write_text("hunter2")
    session, client, terminal = make_session(repo, replies=["ok"])
    session.handle("/add app.py")
    (repo / "app.py").unlink()
    (repo / "app.py").symlink_to(tmp_path / "secret.txt")

    session.handle("/ask what does app.py do?")

    assert "hunter2" not in client.calls[0]["messages"][0]["content"]
    assert "Dropped app.py from the chat" in terminal.text
