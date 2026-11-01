import pytest

from wordcount import main


@pytest.fixture
def notes(tmp_path):
    path = tmp_path / "notes.txt"
    path.write_text("one two\nthree four five\nsix\n")
    return str(path)


def test_default_still_counts_words(notes, capsys):
    assert main([notes]) == 0
    assert capsys.readouterr().out.strip() == "6"


def test_lines_flag(notes, capsys):
    assert main(["--lines", notes]) == 0
    assert capsys.readouterr().out.strip() == "3"


def test_lines_flag_after_path(notes, capsys):
    assert main([notes, "--lines"]) == 0
    assert capsys.readouterr().out.strip() == "3"


def test_last_line_without_newline(tmp_path, capsys):
    path = tmp_path / "short.txt"
    path.write_text("a\nb")
    assert main(["--lines", str(path)]) == 0
    assert capsys.readouterr().out.strip() == "2"
