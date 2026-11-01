# /test: run the test command, and on failure ask the model for a fix that
# goes through the same diff + y/n flow as /edit.

import sys

from tests.pair_helpers import edit_block, make_session

BUGGY = "def total(xs):\n    return sum(xs) + 1\n"
CHECK = "from app import total\nassert total([1, 2]) == 3, 'total is wrong'\nprint('ok')\n"
CHECK_COMMAND = f'"{sys.executable}" check.py'


def setup_repo(root, app_source: str) -> None:
    (root / "app.py").write_text(app_source)
    (root / "check.py").write_text(CHECK)


def test_passing_tests_do_not_call_the_model(tmp_path):
    setup_repo(tmp_path, "def total(xs):\n    return sum(xs)\n")
    session, client, terminal = make_session(tmp_path, test_command=CHECK_COMMAND)

    session.handle("/test")

    assert client.calls == []
    assert "ok" in terminal.text
    assert "Tests passed." in terminal.text


def test_failing_tests_go_to_the_model_and_fix_is_applied(tmp_path):
    setup_repo(tmp_path, BUGGY)
    fix = edit_block("app.py", "    return sum(xs) + 1\n", "    return sum(xs)\n")
    session, client, terminal = make_session(
        tmp_path, replies=[fix], answers=["y"], test_command=CHECK_COMMAND
    )
    session.handle("/add app.py")

    session.handle("/test")

    prompt = client.calls[0]["messages"][-1]["content"]
    assert "total is wrong" in prompt  # the failure output was sent
    assert "Tests failed (exit code 1)" in terminal.text
    assert (tmp_path / "app.py").read_text() == "def total(xs):\n    return sum(xs)\n"

    session.handle("/test")  # and now they pass
    assert terminal.text.endswith("Tests passed.")


def test_declined_fix_leaves_files_alone(tmp_path):
    setup_repo(tmp_path, BUGGY)
    fix = edit_block("app.py", "    return sum(xs) + 1\n", "    return sum(xs)\n")
    session, _, _ = make_session(tmp_path, replies=[fix], answers=["n"], test_command=CHECK_COMMAND)
    session.handle("/test")
    assert (tmp_path / "app.py").read_text() == BUGGY


def test_argument_overrides_the_configured_command(tmp_path):
    setup_repo(tmp_path, BUGGY)
    session, client, terminal = make_session(tmp_path, test_command=CHECK_COMMAND)
    session.handle(f'/test "{sys.executable}" -c "print(123)"')
    assert "123" in terminal.text
    assert client.calls == []


def test_long_failure_output_is_trimmed(tmp_path):
    noisy = f'"{sys.executable}" -c "print(\'x\' * 50000); raise SystemExit(1)"'
    session, client, _ = make_session(tmp_path, replies=["No idea."], test_command=noisy)
    session.handle("/test")
    assert len(client.calls[0]["messages"][-1]["content"]) < 5000


def test_hint_when_no_files_are_added(tmp_path):
    setup_repo(tmp_path, BUGGY)
    session, _, terminal = make_session(tmp_path, replies=["No idea."], test_command=CHECK_COMMAND)
    session.handle("/test")
    assert "/add the files involved" in terminal.text


def test_test_output_is_escaped(tmp_path):
    (tmp_path / "check.py").write_text("print('ok\\x1b[2J')\n")
    session, _, terminal = make_session(tmp_path, test_command=f'"{sys.executable}" check.py')
    session.handle("/test")
    assert "\x1b" not in terminal.text
    assert "ok\\x1b[2J" in terminal.text
