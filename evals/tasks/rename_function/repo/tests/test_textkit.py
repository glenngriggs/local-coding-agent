from textkit import proc_text, title_line
from textkit.core import word_set


def test_proc_text():
    assert proc_text("  Hello   World ") == "hello world"


def test_word_set():
    assert word_set("a b  A") == {"a", "b"}


def test_title_line():
    assert title_line("Hi", 10) == "--- hi ---"
