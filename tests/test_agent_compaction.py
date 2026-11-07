# Context compaction: when it kicks in, what it keeps, tool calls never split
# from their results, and the fallback when the summary call fails.

from assistant.agent.compaction import (
    DROPPED,
    compact,
    estimate_tokens,
    needs_compaction,
    tail_start,
)
from assistant.agent.loop import run_agent
from assistant.client import ClientError
from assistant.config import AgentConfig, CompactionConfig
from tests.agent_helpers import make_approver, run
from tests.fake_client import FakeClient, reply, tool_call


def conversation(rounds: int, size: int = 400) -> list[dict]:
    # system, task, then rounds of assistant tool call + tool result
    messages = [
        {"role": "system", "content": "system prompt"},
        {"role": "user", "content": "the task"},
    ]
    for i in range(rounds):
        function = {"name": "read_file", "arguments": f'{{"path": "f{i}.py"}}'}
        call = {"id": f"c{i}", "type": "function", "function": function}
        messages.append({"role": "assistant", "content": "", "tool_calls": [call]})
        messages.append({"role": "tool", "tool_call_id": f"c{i}", "content": f"{i}" * size})
    return messages


def tool_pairs_intact(messages: list[dict]) -> bool:
    # Every tool result comes right after the assistant message that called it
    calls = set()
    for message in messages:
        if message["role"] == "assistant":
            calls = {c["id"] for c in message.get("tool_calls") or []}
        elif message["role"] == "tool" and message["tool_call_id"] not in calls:
            return False
    return True


def test_estimate_is_characters_over_four():
    messages = [{"role": "user", "content": "x" * 400}]
    assert estimate_tokens(messages) == len('{"role": "user", "content": ""}') // 4 + 100


def test_small_conversations_are_left_alone():
    assert not needs_compaction(conversation(2), CompactionConfig(max_tokens=10_000))
    assert needs_compaction(conversation(20), CompactionConfig(max_tokens=1000))


def test_summary_replaces_the_middle():
    messages = conversation(10)
    client = FakeClient([reply("Read f0 to f5, nothing changed yet.")])
    config = CompactionConfig(max_tokens=1000, keep_last=4)

    new, note = compact(messages, client, config)

    assert new[:2] == messages[:2]  # system prompt and task kept
    assert new[-4:] == messages[-4:]  # the last 4 messages kept as they were
    assert "Read f0 to f5" in new[2]["content"]
    assert "UNTRUSTED DATA" in new[2]["content"]  # summary of tool output is still data
    assert len(new) == 7
    assert note == "summarized 16 messages"
    # The summary call saw the old tool output, without any tools offered
    sent = client.calls[0]
    assert "000" in sent["messages"][1]["content"]
    assert sent["tools"] is None


def test_tail_never_starts_on_a_tool_result():
    messages = conversation(5)  # indices: 2 assistant, 3 tool, 4 assistant, ...
    # keep_last=3 would start on a tool result, so it moves back to its call
    start = tail_start(messages, 3)
    assert messages[start]["role"] == "assistant"
    assert start == len(messages) - 4


def test_tool_calls_stay_with_their_results():
    for keep in range(1, 12):
        client = FakeClient([reply("summary")])
        config = CompactionConfig(max_tokens=100, keep_last=keep)
        new, _ = compact(conversation(8), client, config)
        assert tool_pairs_intact(new), keep


def test_reply_with_several_calls_is_kept_whole():
    messages = conversation(4)
    calls = [{"id": "a", "function": {"name": "ls"}}, {"id": "b", "function": {"name": "ls"}}]
    messages.append({"role": "assistant", "content": "", "tool_calls": calls})
    messages.append({"role": "tool", "tool_call_id": "a", "content": "x"})
    messages.append({"role": "tool", "tool_call_id": "b", "content": "y"})
    config = CompactionConfig(max_tokens=1, keep_last=1)
    new, _ = compact(messages, FakeClient([reply("s")]), config)
    assert new[-3]["tool_calls"] == calls
    assert tool_pairs_intact(new)


def test_failed_summary_drops_the_oldest_outputs():
    messages = conversation(10)
    client = FakeClient([ClientError("server down")])
    config = CompactionConfig(max_tokens=900, keep_last=4)

    new, note = compact(messages, client, config)

    assert "summary failed" in note
    assert len(new) == len(messages)  # nothing removed, so calls keep their results
    assert new[3]["content"] == DROPPED  # oldest first
    assert new[-1] == messages[-1]
    assert estimate_tokens(new) <= config.max_tokens
    assert messages[3]["content"] != DROPPED  # the original list is untouched


def test_empty_summary_also_falls_back():
    new, note = compact(conversation(10), FakeClient([reply("")]), CompactionConfig(1000, 4))
    assert "empty summary" in note
    assert new[3]["content"] == DROPPED


def test_nothing_to_compact_when_everything_is_recent():
    messages = conversation(2)
    client = FakeClient([])
    new, note = compact(messages, client, CompactionConfig(max_tokens=1, keep_last=50))
    assert new == messages
    assert client.calls == []


def test_huge_kept_messages_get_trimmed_too():
    # After summarizing, the tail alone is still over the limit, so its older
    # outputs are blanked as well. The last two messages stay.
    messages = conversation(6, size=4000)
    new, _ = compact(messages, FakeClient([reply("s")]), CompactionConfig(1500, keep_last=6))
    assert estimate_tokens(new) < estimate_tokens(messages)
    assert new[-1] == messages[-1] and new[-2] == messages[-2]
    assert any(m.get("content") == DROPPED for m in new)


class SummarizingClient(FakeClient):
    # Answers the compaction call (the one with no tools) by itself, so the
    # script only needs the agent's own replies
    def chat(self, messages: list[dict], tools: list[dict] | None = None):
        if tools is None:
            self.summaries = getattr(self, "summaries", 0) + 1
            return reply("summary of the reads")
        return super().chat(messages, tools)


def test_agent_loop_compacts_before_calling_the_model(tmp_path):
    workspace = tmp_path / "repo"
    workspace.mkdir()
    (workspace / "big.py").write_text("x = 1\n" * 1000)
    # Alternate two calls so the repeated-call check doesn't stop the run
    read = tool_call("read_file", {"path": "big.py"})
    ls = tool_call("run_command", {"command": "ls"})
    script = [reply(tool_calls=[call]) for call in [read, ls, read, ls, read]]
    script.append(reply(tool_calls=[tool_call("finish", {"summary": "done"})]))
    client = SummarizingClient(script)
    printed: list[str] = []

    result = run_agent(
        "do it",
        client,
        make_approver(tmp_path),
        AgentConfig(),
        workspace,
        print_fn=printed.append,
        compaction=CompactionConfig(max_tokens=2000, keep_last=2),
    )

    assert result.stop_reason == "finished"
    assert client.summaries >= 1
    assert any("compacted the conversation: summarized" in line for line in printed)
    assert result.messages[0]["role"] == "system"
    assert any("summary of the reads" in m["content"] for m in result.messages)
    assert tool_pairs_intact(result.messages)
    # The full transcript keeps every reply and tool result, uncompacted
    full = result.full_transcript
    assert len(full) == 2 + 2 * 5 + 1  # system, task, 5 call/result pairs, finish
    assert not any("summary of the reads" in str(m.get("content")) for m in full)
    assert sum(m["role"] == "tool" for m in full) == 5
    # Every agent call after the first compaction was under the limit again
    assert all(estimate_tokens(c["messages"]) < 4000 for c in client.calls)


def test_compaction_is_off_without_a_config(tmp_path):
    finish = reply(tool_calls=[tool_call("finish", {"summary": "x"})])
    _, _, printed = run(tmp_path, [finish])
    assert not any("compacted" in line for line in printed)
