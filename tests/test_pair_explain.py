# /explain: a whole file, or one function or class found with ast.

from assistant.pair.repl import find_symbol
from tests.pair_helpers import make_session

SOURCE = '''import functools


def helper():
    return 1


class Cart:
    def __init__(self):
        self.items = []

    @functools.cache
    def total(self):
        return sum(self.items)
'''


def test_explain_whole_file(tmp_path):
    (tmp_path / "cart.py").write_text(SOURCE)
    session, client, terminal = make_session(tmp_path, replies=["It is a shopping cart."])

    session.handle("/explain cart.py")

    prompt = client.calls[0]["messages"][-1]["content"]
    assert "Explain what cart.py does" in prompt
    assert "class Cart:" in prompt and "def helper():" in prompt
    assert "It is a shopping cart." in terminal.text


def test_explain_one_symbol_sends_only_that_code(tmp_path):
    (tmp_path / "cart.py").write_text(SOURCE)
    session, client, _ = make_session(tmp_path, replies=["Adds up the items."])

    session.handle("/explain cart.py:total")

    prompt = client.calls[0]["messages"][-1]["content"]
    assert "Explain what total in cart.py does" in prompt
    assert "@functools.cache" in prompt  # decorators come along
    assert "def helper" not in prompt


def test_explain_unknown_symbol(tmp_path):
    (tmp_path / "cart.py").write_text(SOURCE)
    session, client, terminal = make_session(tmp_path)
    session.handle("/explain cart.py:checkout")
    assert client.calls == []
    assert "No function or class named checkout in cart.py" in terminal.text


def test_explain_symbol_in_non_python_file_uses_whole_file(tmp_path):
    (tmp_path / "app.js").write_text("function go() { return 1 }\n")
    session, client, _ = make_session(tmp_path, replies=["It returns 1."])
    session.handle("/explain app.js:go")
    prompt = client.calls[0]["messages"][-1]["content"]
    assert "go in app.js" in prompt
    assert "function go()" in prompt


def test_explain_missing_file(tmp_path):
    session, client, terminal = make_session(tmp_path)
    session.handle("/explain nope.py")
    assert client.calls == []
    assert "file not found" in terminal.text


def test_explain_outside_repo(tmp_path):
    session, client, terminal = make_session(tmp_path)
    session.handle("/explain ../../etc/passwd")
    assert client.calls == []
    assert "outside the repo root" in terminal.text


def test_find_symbol_finds_classes_and_methods():
    assert find_symbol(SOURCE, "Cart").startswith("class Cart:")
    assert find_symbol(SOURCE, "helper") == "def helper():\n    return 1"
    assert find_symbol(SOURCE, "missing") is None
    assert find_symbol("def broken(:\n", "broken") is None
