# /edit: parsing SEARCH/REPLACE blocks, the diff + y/n flow, and the ways an
# edit can go wrong.

import pytest

from assistant.pair import edits
from assistant.pair.edits import EditError, parse_blocks, plan_changes
from tests.pair_helpers import edit_block, make_session

BUGGY = "def total(xs):\n    return sum(xs) + 1\n"
FIXED = "def total(xs):\n    return sum(xs)\n"
FIX_BLOCK = edit_block("app.py", "    return sum(xs) + 1\n", "    return sum(xs)\n")


# --- parsing and planning ---


def test_parse_one_block():
    blocks = parse_blocks("Here's the fix:\n\n" + FIX_BLOCK + "\nThat should do it.")
    assert len(blocks) == 1
    assert blocks[0].path == "app.py"
    assert blocks[0].search == "    return sum(xs) + 1\n"
    assert blocks[0].replace == "    return sum(xs)\n"


def test_parse_handles_code_fences_and_decorated_paths():
    text = "**app.py**\n```python\n" + FIX_BLOCK.split("\n", 1)[1] + "```\n"
    blocks = parse_blocks(text)
    assert blocks[0].path == "app.py"
    assert blocks[0].search == "    return sum(xs) + 1\n"


def test_parse_several_blocks():
    text = FIX_BLOCK + "\n" + edit_block("notes.md", "", "hello\n")
    blocks = parse_blocks(text)
    assert [b.path for b in blocks] == ["app.py", "notes.md"]
    assert blocks[1].search == ""


def test_reply_without_blocks_parses_to_nothing():
    assert parse_blocks("I'm not sure what you want me to change.") == []


def test_block_missing_divider_is_an_error():
    text = "app.py\n<<<<<<< SEARCH\nold\n>>>>>>> REPLACE\n"
    with pytest.raises(EditError, match="block 1 \\(app.py\\) is missing its ======="):
        parse_blocks(text)


def test_block_missing_replace_marker_is_an_error():
    text = "app.py\n<<<<<<< SEARCH\nold\n=======\nnew\n"
    with pytest.raises(EditError, match="missing its >>>>>>> REPLACE"):
        parse_blocks(text)


def test_block_without_path_is_an_error():
    text = "<<<<<<< SEARCH\nold\n=======\nnew\n>>>>>>> REPLACE\n"
    with pytest.raises(EditError, match="no file path"):
        parse_blocks(text)


def test_plan_replaces_matching_text(tmp_path):
    (tmp_path / "app.py").write_text(BUGGY)
    changes = plan_changes(tmp_path, parse_blocks(FIX_BLOCK))
    assert len(changes) == 1
    assert (changes[0].old, changes[0].new) == (BUGGY, FIXED)
    assert (tmp_path / "app.py").read_text() == BUGGY  # nothing written yet


def test_plan_matches_last_line_without_newline(tmp_path):
    (tmp_path / "app.py").write_text("x = 1\ny = 2")
    changes = plan_changes(tmp_path, parse_blocks(edit_block("app.py", "y = 2\n", "y = 3\n")))
    assert changes[0].new == "x = 1\ny = 3"


def test_plan_ignores_extra_blank_line_at_end_of_file(tmp_path):
    (tmp_path / "app.py").write_text("x = 1\ny = 2\n")
    block = edit_block("app.py", "y = 2\n\n", "y = 3\n\n")
    changes = plan_changes(tmp_path, parse_blocks(block))
    assert changes[0].new == "x = 1\ny = 3\n"


def test_plan_search_not_found(tmp_path):
    (tmp_path / "app.py").write_text(BUGGY)
    block = edit_block("app.py", "    return 42\n", "    return 0\n")
    with pytest.raises(EditError, match="block 1 \\(app.py\\): SEARCH text was not found"):
        plan_changes(tmp_path, parse_blocks(block))


def test_plan_refuses_path_traversal(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    with pytest.raises(EditError, match="outside the repo root"):
        plan_changes(repo, parse_blocks(edit_block("../x", "", "pwned\n")))


def test_plan_empty_search_on_existing_file_is_an_error(tmp_path):
    (tmp_path / "app.py").write_text(BUGGY)
    with pytest.raises(EditError, match="SEARCH is empty but the file already has content"):
        plan_changes(tmp_path, parse_blocks(edit_block("app.py", "", "x = 1\n")))


def test_plan_search_in_missing_file(tmp_path):
    with pytest.raises(EditError, match="ghost.py does not exist"):
        plan_changes(tmp_path, parse_blocks(edit_block("ghost.py", "x\n", "y\n")))


def test_diff_shows_old_and_new_lines(tmp_path):
    (tmp_path / "app.py").write_text(BUGGY)
    diff = edits.render_diff(plan_changes(tmp_path, parse_blocks(FIX_BLOCK)))
    assert "--- a/app.py" in diff
    assert "+++ b/app.py" in diff
    assert "-    return sum(xs) + 1" in diff
    assert "+    return sum(xs)" in diff


def test_diff_for_new_file(tmp_path):
    changes = plan_changes(tmp_path, parse_blocks(edit_block("new.py", "", "x = 1\n")))
    assert "--- /dev/null" in edits.render_diff(changes)


# --- the /edit command ---


def test_edit_applies_after_yes(tmp_path):
    (tmp_path / "app.py").write_text(BUGGY)
    session, client, terminal = make_session(tmp_path, replies=[FIX_BLOCK], answers=["y"])
    session.handle("/add app.py")

    session.handle("/edit remove the + 1")

    assert (tmp_path / "app.py").read_text() == FIXED
    assert "<<<<<<< SEARCH" in client.calls[0]["messages"][0]["content"]  # edit rules sent
    assert "+    return sum(xs)" in terminal.text
    assert "Applied edits to app.py." in terminal.text
    assert len(session.undo_stack) == 1


def test_edit_creates_new_file_in_subfolder(tmp_path):
    block = edit_block("pkg/new.py", "", "x = 1\n")
    session, _, _ = make_session(tmp_path, replies=[block], answers=["y"])
    session.handle("/edit add pkg/new.py")
    assert (tmp_path / "pkg" / "new.py").read_text() == "x = 1\n"


def test_edit_declined_leaves_files_unchanged(tmp_path):
    (tmp_path / "app.py").write_text(BUGGY)
    session, _, terminal = make_session(tmp_path, replies=[FIX_BLOCK], answers=["n"])
    session.handle("/edit remove the + 1")
    assert (tmp_path / "app.py").read_text() == BUGGY
    assert "Edits discarded." in terminal.text
    assert session.undo_stack == []


def test_edit_retries_once_with_the_error(tmp_path):
    (tmp_path / "app.py").write_text(BUGGY)
    wrong = edit_block("app.py", "    return sum(x) + 1\n", "    return sum(x)\n")
    session, client, terminal = make_session(tmp_path, replies=[wrong, FIX_BLOCK], answers=["y"])

    session.handle("/edit remove the + 1")

    assert (tmp_path / "app.py").read_text() == FIXED
    retry_prompt = client.calls[1]["messages"][-1]["content"]
    assert "SEARCH text was not found" in retry_prompt
    assert "Asking the model for a corrected edit" in terminal.text


def test_edit_that_fails_twice_changes_nothing(tmp_path):
    (tmp_path / "app.py").write_text(BUGGY)
    wrong = edit_block("app.py", "    return 42\n", "    return 0\n")
    session, client, terminal = make_session(tmp_path, replies=[wrong, wrong], answers=["y"])

    session.handle("/edit remove the + 1")

    assert len(client.calls) == 2  # one retry, no more
    assert (tmp_path / "app.py").read_text() == BUGGY
    assert "Edit failed again: block 1 (app.py): SEARCH text was not found" in terminal.text
    assert "No files were changed." in terminal.text
    assert session.undo_stack == []


def test_edit_where_one_block_fails_applies_nothing(tmp_path):
    (tmp_path / "app.py").write_text(BUGGY)
    bad = edit_block("app.py", "nope\n", "still nope\n")
    session, _, terminal = make_session(tmp_path, replies=[FIX_BLOCK + bad] * 2, answers=["y"])
    session.handle("/edit fix it")
    assert (tmp_path / "app.py").read_text() == BUGGY
    assert "block 2 (app.py)" in terminal.text


def test_malformed_blocks_are_retried_then_reported(tmp_path):
    (tmp_path / "app.py").write_text(BUGGY)
    broken = "app.py\n<<<<<<< SEARCH\n    return sum(xs) + 1\n"
    session, client, terminal = make_session(tmp_path, replies=[broken, broken])
    session.handle("/edit remove the + 1")
    assert len(client.calls) == 2
    assert "is missing its =======" in terminal.text
    assert (tmp_path / "app.py").read_text() == BUGGY


def test_path_traversal_in_edit_writes_nothing(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    evil = edit_block("../x", "", "pwned\n")
    session, _, terminal = make_session(repo, replies=[evil, evil], answers=["y"])
    session.handle("/edit make a file")
    assert not (tmp_path / "x").exists()
    assert "outside the repo root" in terminal.text


def test_reply_without_blocks_applies_nothing(tmp_path):
    session, _, terminal = make_session(tmp_path, replies=["Which file do you mean?"])
    session.handle("/edit fix the bug")
    assert "Which file do you mean?" in terminal.text
    assert "No edit blocks in the reply" in terminal.text


@pytest.mark.parametrize("path", [".git/hooks/pre-commit", "sub/.git/config", ".GIT/config"])
def test_plan_refuses_paths_inside_git(tmp_path, path):
    # A hook in .git would run on the next commit
    with pytest.raises(EditError, match="inside .git"):
        plan_changes(tmp_path, parse_blocks(edit_block(path, "", "#!/bin/sh\n")))


def test_plan_refuses_a_symlink_into_git(tmp_path):
    (tmp_path / ".git" / "hooks").mkdir(parents=True)
    (tmp_path / "hook.sh").symlink_to(tmp_path / ".git" / "hooks" / "pre-commit")
    with pytest.raises(EditError, match="inside .git"):
        plan_changes(tmp_path, parse_blocks(edit_block("hook.sh", "", "#!/bin/sh\n")))


def test_control_characters_in_the_diff_are_escaped(tmp_path):
    # \x1b[1A moves the cursor up, which could hide the real line in the diff
    (tmp_path / "app.py").write_text(BUGGY)
    sneaky = edit_block("app.py", "    return sum(xs) + 1\n", "    return 0\x1b[1A\n")
    session, _, terminal = make_session(tmp_path, replies=[sneaky], answers=["n"])
    session.handle("/edit fix it")
    assert "\x1b" not in terminal.text
    assert "return 0\\x1b[1A" in terminal.text
