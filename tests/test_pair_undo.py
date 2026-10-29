# /undo: put files back the way they were before the last /edit.

from tests.pair_helpers import edit_block, make_session


def test_undo_restores_the_previous_contents(tmp_path):
    path = tmp_path / "app.py"
    path.write_text("x = 1\n")
    block = edit_block("app.py", "x = 1\n", "x = 2\n")
    session, _, terminal = make_session(tmp_path, replies=[block], answers=["y"])

    session.handle("/edit set x to 2")
    assert path.read_text() == "x = 2\n"
    session.handle("/undo")

    assert path.read_text() == "x = 1\n"
    assert "Undid the last edit to app.py." in terminal.text


def test_undo_deletes_a_file_the_edit_created(tmp_path):
    block = edit_block("new.py", "", "x = 1\n")
    session, _, _ = make_session(tmp_path, replies=[block], answers=["y"])
    session.handle("/edit add new.py")
    assert (tmp_path / "new.py").exists()

    session.handle("/undo")

    assert not (tmp_path / "new.py").exists()


def test_undo_goes_back_one_edit_at_a_time(tmp_path):
    path = tmp_path / "app.py"
    path.write_text("x = 1\n")
    first = edit_block("app.py", "x = 1\n", "x = 2\n")
    second = edit_block("app.py", "x = 2\n", "x = 3\n")
    session, _, _ = make_session(tmp_path, replies=[first, second], answers=["y", "y"])
    session.handle("/edit one")
    session.handle("/edit two")

    session.handle("/undo")
    assert path.read_text() == "x = 2\n"
    session.handle("/undo")
    assert path.read_text() == "x = 1\n"


def test_undo_with_nothing_to_undo(tmp_path):
    session, _, terminal = make_session(tmp_path)
    session.handle("/undo")
    assert "Nothing to undo." in terminal.text
