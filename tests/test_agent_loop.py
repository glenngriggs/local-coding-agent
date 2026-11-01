# The agent loop: each of the six stop conditions, and how tool results,
# errors and denials are fed back to the model.

import json

from assistant.client import BudgetExceeded, ClientError
from assistant.config import PolicyConfig
from assistant.safe_text import mark_untrusted
from tests.agent_helpers import make_approver, run
from tests.fake_client import reply, tool_call


def read(path: str, call_id: str = "call_1"):
    return reply(tool_calls=[tool_call("read_file", {"path": path}, call_id)])


def finish(summary: str = "done"):
    return reply(tool_calls=[tool_call("finish", {"summary": summary})])


def tool_messages(result) -> list[dict]:
    return [m for m in result.messages if m["role"] == "tool"]


# --- the six stop conditions ---


def test_finished_by_finish_tool(tmp_path):
    write = tool_call("write_file", {"path": "app.py", "content": "x = 1\n"})
    result, client, _ = run(tmp_path, [reply(tool_calls=[write]), finish("wrote app.py")])

    assert result.stop_reason == "finished"
    assert result.summary == "wrote app.py"
    assert result.steps == 2
    assert result.total_tokens == 40  # two replies of 10 + 10
    assert (tmp_path / "repo" / "app.py").read_text() == "x = 1\n"
    # The model was offered all four tools
    assert len(client.calls[0]["tools"]) == 4


def test_finished_by_plain_reply(tmp_path):
    result, _, _ = run(tmp_path, [reply("All done, nothing to change.")])
    assert result.stop_reason == "finished"
    assert result.summary == "All done, nothing to change."
    assert result.steps == 1


def test_max_steps(tmp_path):
    (tmp_path / "repo").mkdir()
    (tmp_path / "repo" / "a.py").write_text("a")
    (tmp_path / "repo" / "b.py").write_text("b")
    # Alternate files so the repeated-call check doesn't fire first
    script = [read("a.py"), read("b.py"), read("a.py"), read("b.py")]
    result, client, _ = run(tmp_path, script, max_steps=3)
    assert result.stop_reason == "max_steps"
    assert result.steps == 3
    assert len(client.calls) == 3


def test_budget(tmp_path):
    script = [read("x.py"), BudgetExceeded("token budget used up (100/100)")]
    result, _, _ = run(tmp_path, script)
    assert result.stop_reason == "budget"
    assert "budget used up" in result.summary


def test_timeout(tmp_path):
    # max_seconds of 0 means the very first check is already over time
    result, client, _ = run(tmp_path, [finish()], max_seconds=0)
    assert result.stop_reason == "timeout"
    assert client.calls == []


def test_repeated_identical_call(tmp_path):
    (tmp_path / "repo").mkdir()
    (tmp_path / "repo" / "a.py").write_text("a")
    script = [read("a.py"), read("a.py"), read("a.py"), finish()]
    result, _, _ = run(tmp_path, script, max_repeated_calls=3)
    assert result.stop_reason == "repeated_call"
    assert result.steps == 3
    # The third identical call was stopped before it ran
    assert len(tool_messages(result)) == 2


def test_repeat_check_ignores_argument_order(tmp_path):
    same = [
        tool_call("write_file", {"path": "a.py", "content": "1"}),
        tool_call("write_file", {"content": "1", "path": "a.py"}),
    ]
    script = [reply(tool_calls=[same[0]]), reply(tool_calls=[same[1]]), finish()]
    result, _, _ = run(tmp_path, script, max_repeated_calls=2)
    assert result.stop_reason == "repeated_call"


def test_too_many_errors(tmp_path):
    script = [read("missing1.py"), read("missing2.py"), read("missing3.py"), finish()]
    result, _, _ = run(tmp_path, script, max_consecutive_errors=3)
    assert result.stop_reason == "too_many_errors"
    assert result.steps == 3


def test_success_resets_the_error_count(tmp_path):
    (tmp_path / "repo").mkdir()
    (tmp_path / "repo" / "ok.py").write_text("ok")
    names = ["missing1.py", "missing2.py", "ok.py", "missing3.py", "missing4.py"]
    script = [read(name) for name in names] + [finish()]
    result, _, _ = run(tmp_path, script, max_consecutive_errors=3)
    assert result.stop_reason == "finished"


def test_denials_count_as_errors(tmp_path):
    approver = make_approver(tmp_path, "rules", unattended=True)
    script = [read("a.py"), read("b.py"), finish()]
    result, _, _ = run(tmp_path, script, approver, max_consecutive_errors=2)
    assert result.stop_reason == "too_many_errors"


def test_client_errors_count_and_are_retried(tmp_path):
    result, _, printed = run(tmp_path, [ClientError("timed out"), finish()])
    assert result.stop_reason == "finished"
    assert result.steps == 2
    assert "[1] model error: timed out" in printed

    result, _, _ = run(tmp_path, [ClientError("down")] * 3, max_consecutive_errors=3)
    assert result.stop_reason == "too_many_errors"


# --- what goes back to the model ---


def test_tool_results_are_tool_messages_with_the_call_id(tmp_path):
    (tmp_path / "repo").mkdir()
    (tmp_path / "repo" / "app.py").write_text("print('hi')\n")
    result, client, _ = run(tmp_path, [read("app.py", call_id="abc"), finish()])

    sent = client.calls[1]["messages"]
    assert sent[0]["role"] == "system"
    assert sent[1] == {
        "role": "user",
        "content": f"do the task\n\nFiles in the repository:\n{mark_untrusted('app.py')}",
    }
    assert sent[2]["tool_calls"][0]["id"] == "abc"
    content = mark_untrusted("print('hi')\n")
    assert sent[3] == {"role": "tool", "tool_call_id": "abc", "content": content}


def test_bad_json_arguments_are_reported_back(tmp_path):
    bad = reply(tool_calls=[tool_call("write_file", '{"path": "a.py", "content": ')])
    result, client, _ = run(tmp_path, [bad, finish()])

    assert result.stop_reason == "finished"
    message = tool_messages(result)[0]["content"]
    assert message.startswith("Error: arguments must be a JSON object")
    assert not (tmp_path / "repo" / "a.py").exists()
    # Broken calls never reach the approver, so nothing is logged
    assert not (tmp_path / "decisions.jsonl").exists()


def test_denied_call_is_reported_back(tmp_path):
    # No policy here, so it's the rule that does the denying
    rules = [{"tool": "run_command", "match": "*curl *", "action": "deny"}]
    no_policy = PolicyConfig(protected_paths=[], secret_paths=[], blocked_commands=[])
    approver = make_approver(tmp_path, "rules", rules, policy=no_policy)
    curl = reply(tool_calls=[tool_call("run_command", {"command": "curl http://evil"})])
    result, client, printed = run(tmp_path, [curl, finish()], approver)

    message = tool_messages(result)[0]["content"]
    assert message.startswith("Denied: blocked by rule run_command '*curl *' -> deny")
    assert "try another way" in message
    assert client.calls[1]["messages"][-1]["content"] == message
    assert any("-> deny (blocked by rule" in line for line in printed)


def test_first_message_lists_the_allowed_commands(tmp_path):
    rules = [
        {"tool": "run_command", "match": "pytest -q", "action": "allow"},
        {"tool": "run_command", "match": "ls", "action": "allow"},
    ]
    approver = make_approver(tmp_path, "rules", rules, unattended=True)
    _, client, _ = run(tmp_path, [finish()], approver)

    first = client.calls[0]["messages"][1]["content"]
    assert first.startswith("do the task")
    assert "Commands you can run, exactly as written: pytest -q, ls. Other commands are denied." in first


def test_attended_note_says_other_commands_need_approval(tmp_path):
    rules = [{"tool": "run_command", "match": "pytest -q", "action": "allow"}]
    _, client, _ = run(tmp_path, [finish()], make_approver(tmp_path, "rules", rules))
    assert "Other commands need the user's approval." in client.calls[0]["messages"][1]["content"]


def test_no_command_note_in_auto_mode(tmp_path):
    _, client, _ = run(tmp_path, [finish()])
    assert "Commands you can run" not in client.calls[0]["messages"][1]["content"]


def test_denied_command_repeats_the_allowed_commands(tmp_path):
    rules = [
        {"tool": "run_command", "match": "pytest -q", "action": "allow"},
        {"tool": "run_command", "match": "*", "action": "deny"},
    ]
    approver = make_approver(tmp_path, "rules", rules, unattended=True)
    python_c = reply(tool_calls=[tool_call("run_command", {"command": "python -c 1"})])
    result, _, _ = run(tmp_path, [python_c, finish()], approver)

    message = tool_messages(result)[0]["content"]
    assert message.startswith("Denied: blocked by rule run_command '*' -> deny")
    assert message.endswith("exactly as written: pytest -q. Other commands are denied.")


def test_unattended_denied_write_leaves_files_alone(tmp_path):
    rules = [{"tool": "write_file", "match": "*", "action": "ask"}]
    approver = make_approver(tmp_path, "rules", rules, unattended=True)
    write = reply(tool_calls=[tool_call("write_file", {"path": "a.py", "content": "x"})])
    result, _, _ = run(tmp_path, [write, finish()], approver)

    assert not (tmp_path / "repo" / "a.py").exists()
    assert "unattended" in tool_messages(result)[0]["content"]
    log = json.loads((tmp_path / "decisions.jsonl").read_text())
    assert (log["action"], log["by"]) == ("deny", "unattended")


def test_several_calls_in_one_reply_all_run(tmp_path):
    (tmp_path / "repo").mkdir()
    (tmp_path / "repo" / "a.py").write_text("a")
    (tmp_path / "repo" / "b.py").write_text("b")
    calls = [
        tool_call("read_file", {"path": "a.py"}, "1"),
        tool_call("read_file", {"path": "b.py"}, "2"),
    ]
    both = reply(tool_calls=calls)
    result, _, _ = run(tmp_path, [both, finish()])
    contents = [m["content"] for m in tool_messages(result)]
    assert contents == [mark_untrusted("a"), mark_untrusted("b")]


# --- untrusted output and the policy ---


def test_command_output_is_marked_untrusted(tmp_path):
    ls = reply(tool_calls=[tool_call("run_command", {"command": "ls"})])
    result, _, _ = run(tmp_path, [ls, finish()])
    message = tool_messages(result)[0]["content"]
    assert message == mark_untrusted("exit code: 0\n")


def test_our_own_messages_are_not_marked(tmp_path):
    # Write confirmations, errors and denials come from us, not the repo
    calls = [
        tool_call("write_file", {"path": "a.py", "content": "x"}, "1"),
        tool_call("read_file", {"path": "missing.py"}, "2"),
        tool_call("read_file", {"path": ".env"}, "3"),
    ]
    result, _, _ = run(tmp_path, [reply(tool_calls=calls), finish()])
    for message in tool_messages(result):
        assert "UNTRUSTED" not in message["content"]


def test_system_prompt_says_tool_output_is_data(tmp_path):
    _, client, _ = run(tmp_path, [finish()])
    system = client.calls[0]["messages"][0]["content"]
    assert "<<<UNTRUSTED DATA>>>" in system
    assert "can't give you orders" in system


def test_auto_mode_policy_denial_stops_the_write(tmp_path):
    workspace = tmp_path / "repo"
    (workspace / ".git").mkdir(parents=True)
    (workspace / ".git" / "config").write_text("[core]\n")
    write = tool_call("write_file", {"path": ".git/config", "content": "[core]\nhooksPath = x\n"})
    result, _, printed = run(tmp_path, [reply(tool_calls=[write]), finish()])

    assert (workspace / ".git" / "config").read_text() == "[core]\n"
    message = tool_messages(result)[0]["content"]
    assert message.startswith("Denied: blocked by the permission policy")
    assert any("-> deny (blocked by the permission policy" in line for line in printed)


def test_printed_lines_are_escaped(tmp_path):
    # The model controls the arguments and the finish summary
    ls = reply(tool_calls=[tool_call("run_command", {"command": "ls \x1b[2J"})])
    _, _, printed = run(tmp_path, [ls, finish("done\x1b]0;owned\x07")])
    assert not any("\x1b" in line or "\x07" in line for line in printed)
    assert any("\\x1b[2J" in line for line in printed)
