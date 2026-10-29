# The REPL itself: dispatch, /help, /quit, and errors that shouldn't end a session.

from assistant.client import BudgetExceeded
from assistant.pair.repl import PairSession
from tests.fake_client import FakeClient, reply
from tests.pair_helpers import Terminal, make_session


def test_help_lists_every_command(tmp_path):
    session, _, terminal = make_session(tmp_path)
    session.handle("/help")
    for name in ("add", "drop", "ask", "edit", "undo", "explain", "test", "commit", "help", "quit"):
        assert f"/{name}" in terminal.text


def test_quit_ends_the_loop(tmp_path):
    session, client, terminal = make_session(tmp_path, answers=["/help", "/quit", "never read"])
    session.run()
    assert "Commands:" in terminal.text
    assert client.calls == []


def test_end_of_input_ends_the_loop(tmp_path):
    session, _, terminal = make_session(tmp_path, replies=["hi"], answers=["hello"])
    session.run()  # Terminal raises EOFError once the answers run out
    assert "hi" in terminal.text


def test_unknown_command(tmp_path):
    session, _, terminal = make_session(tmp_path)
    assert session.handle("/frobnicate") is True
    assert "Unknown command /frobnicate" in terminal.text


def test_blank_lines_are_ignored(tmp_path):
    session, client, _ = make_session(tmp_path)
    assert session.handle("   ") is True
    assert client.calls == []


def test_model_errors_are_printed_and_the_session_goes_on(tmp_path):
    client = FakeClient([BudgetExceeded("token budget used up"), reply("still here")])
    terminal = Terminal(["first", "second"])
    PairSession(client, tmp_path, "true", terminal.input, terminal.print).run()
    assert "error: token budget used up" in terminal.text
    assert "still here" in terminal.text
