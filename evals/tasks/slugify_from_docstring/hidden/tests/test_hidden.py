from text_utils import slugify


def test_docstring_examples():
    assert slugify("Hello, World!") == "hello-world"
    assert slugify("  Python 3.12 notes ") == "python-3-12-notes"
    assert slugify("--- ---") == ""


def test_already_a_slug():
    assert slugify("already-a-slug") == "already-a-slug"


def test_runs_collapse_to_one_hyphen():
    assert slugify("a   &&  b") == "a-b"


def test_underscores_and_mixed_case():
    assert slugify("My_File NAME") == "my-file-name"


def test_non_ascii_is_a_separator():
    assert slugify("café au lait") == "caf-au-lait"


def test_empty():
    assert slugify("") == ""
