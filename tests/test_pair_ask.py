# /ask and plain-text questions: what gets sent to the model.

from assistant.pair.repl import MAX_HISTORY
from tests.pair_helpers import make_session


def test_ask_sends_system_prompt_files_and_question(tmp_path):
    (tmp_path / "app.py").write_text("def total(xs):\n    return sum(xs)\n")
    session, client, terminal = make_session(tmp_path, replies=["It adds the numbers."])
    session.handle("/add app.py")

    session.handle("/ask what does total do?")

    messages = client.calls[0]["messages"]
    assert messages[0]["role"] == "system"
    assert "def total(xs):" in messages[0]["content"]
    assert messages[-1] == {"role": "user", "content": "what does total do?"}
    assert "It adds the numbers." in terminal.text


def test_plain_text_is_a_question(tmp_path):
    session, client, terminal = make_session(tmp_path, replies=["Hello."])
    session.handle("hi there")
    assert client.calls[0]["messages"][-1]["content"] == "hi there"
    assert "Hello." in terminal.text


def test_history_is_sent_with_the_next_question(tmp_path):
    session, client, _ = make_session(tmp_path, replies=["first answer", "second answer"])
    session.handle("first question")
    session.handle("second question")

    contents = [m["content"] for m in client.calls[1]["messages"][1:]]
    assert contents == ["first question", "first answer", "second question"]


def test_history_is_bounded(tmp_path):
    rounds = MAX_HISTORY  # twice as many messages as we keep
    session, client, _ = make_session(tmp_path, replies=[f"a{i}" for i in range(rounds)])
    for i in range(rounds):
        session.handle(f"q{i}")

    assert len(session.history) == MAX_HISTORY
    assert session.history[-1]["content"] == f"a{rounds - 1}"
    # system prompt + kept history + new question
    assert len(client.calls[-1]["messages"]) == MAX_HISTORY + 2


def test_file_contents_are_not_kept_in_history(tmp_path):
    (tmp_path / "app.py").write_text("SECRET_SAUCE = 1\n")
    session, _, _ = make_session(tmp_path, replies=["ok"])
    session.handle("/add app.py")
    session.handle("what is in app.py?")
    assert all("SECRET_SAUCE" not in m["content"] for m in session.history)


def test_ask_without_question(tmp_path):
    session, client, terminal = make_session(tmp_path)
    session.handle("/ask")
    assert client.calls == []
    assert "Usage: /ask" in terminal.text


def test_model_reply_is_escaped(tmp_path):
    session, _, terminal = make_session(tmp_path, replies=["fine\x1b]0;title\x07 really"])
    session.handle("/ask is it fine?")
    assert terminal.output[-1] == "fine\\x1b]0;title\\x07 really"
