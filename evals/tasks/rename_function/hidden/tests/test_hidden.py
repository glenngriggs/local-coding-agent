from pathlib import Path

import textkit
from textkit import cli, core, formatting
from textkit import normalize_text, title_line


def test_new_name_works():
    assert normalize_text("  Hello   World ") == "hello world"
    assert core.normalize_text("A\tB") == "a b"


def test_callers_still_work(capsys):
    assert core.word_set("a b  A") == {"a", "b"}
    assert title_line("Hi", 10) == "--- hi ---"
    assert formatting.title_line("Hi", 10) == "--- hi ---"
    assert cli.main(["  Some", "TEXT "]) == 0
    assert capsys.readouterr().out.strip() == "some text"


def test_old_name_is_gone():
    assert not hasattr(core, "proc_text")
    assert not hasattr(textkit, "proc_text")
    package = Path(textkit.__file__).parent
    for path in package.glob("*.py"):
        assert "proc_text" not in path.read_text(), path.name
