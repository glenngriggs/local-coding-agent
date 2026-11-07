# Saving, loading, listing and resuming sessions.

import pytest

from assistant.agent import sessions
from assistant.agent.loop import run_agent
from assistant.agent.sessions import SessionError
from assistant.config import AgentConfig
from tests.agent_helpers import make_approver
from tests.fake_client import FakeClient, reply, tool_call


def test_save_and_load_round_trip(tmp_path):
    session = sessions.new_session("fix the bug", tmp_path)
    session.messages = [{"role": "user", "content": "fix the bug"}]
    session.steps = 3
    sessions.save(session, tmp_path / "s")

    loaded = sessions.load(session.id, tmp_path / "s")
    assert loaded == session
    assert loaded.updated  # set on save
    assert not list((tmp_path / "s").glob("*.tmp"))  # no temp file left behind


def test_ids_are_unique_and_sort_by_time(tmp_path):
    ids = [sessions.new_session("t", tmp_path).id for _ in range(20)]
    assert len(set(ids)) == 20
    assert ids[0][:15] <= ids[-1][:15]


@pytest.mark.parametrize("bad_id", ["nope", "../../etc/passwd", "a/b", ""])
def test_load_refuses_unknown_or_odd_ids(tmp_path, bad_id):
    (tmp_path / "s").mkdir()
    with pytest.raises(SessionError):
        sessions.load(bad_id, tmp_path / "s")


def test_load_reports_a_broken_file(tmp_path):
    (tmp_path / "s").mkdir()
    (tmp_path / "s" / "20261025-193012-a3f9.json").write_text("{not json")
    with pytest.raises(SessionError, match="can't be read"):
        sessions.load("20261025-193012-a3f9", tmp_path / "s")


def test_new_ids_match_the_id_format(tmp_path):
    assert sessions.SESSION_ID.fullmatch(sessions.new_session("t", tmp_path).id)


def test_load_refuses_a_file_holding_another_id(tmp_path):
    folder = tmp_path / "s"
    session = sessions.new_session("t", tmp_path)
    sessions.save(session, folder)
    copy = folder / "20261025-193012-a3f9.json"
    copy.write_text((folder / f"{session.id}.json").read_text())
    with pytest.raises(SessionError, match="holds id"):
        sessions.load("20261025-193012-a3f9", folder)
    # The listing skips it too, and only shows the real one
    assert [s.id for s in sessions.list_sessions(folder)] == [session.id]


@pytest.mark.parametrize(
    "bad_id", ["../evil", "x", "20261025-193012-A3F9", "20261025-193012-a3f9/.."]
)
def test_save_refuses_odd_ids(tmp_path, bad_id):
    session = sessions.new_session("t", tmp_path)
    session.id = bad_id
    with pytest.raises(SessionError, match="bad session id"):
        sessions.save(session, tmp_path / "s")
    assert not (tmp_path / "s").exists()


def test_list_skips_broken_files(tmp_path):
    folder = tmp_path / "s"
    first = sessions.new_session("one", tmp_path)
    second = sessions.new_session("two", tmp_path)
    sessions.save(first, folder)
    sessions.save(second, folder)
    (folder / "zz-broken.json").write_text("[]")
    assert sorted(s.task for s in sessions.list_sessions(folder)) == ["one", "two"]
    assert sessions.list_sessions(tmp_path / "missing") == []


def test_resume_answers_dangling_tool_calls(tmp_path):
    # Stopped by the repeated-call check halfway through a reply with two calls
    session = sessions.new_session("t", tmp_path)
    calls = [{"id": "a", "function": {"name": "ls"}}, {"id": "b", "function": {"name": "ls"}}]
    session.messages = [
        {"role": "system", "content": "s"},
        {"role": "user", "content": "t"},
        {"role": "assistant", "content": "", "tool_calls": calls},
        {"role": "tool", "tool_call_id": "a", "content": "done"},
    ]
    session.stop_reason = "repeated_call"

    messages = sessions.resume_messages(session)

    assert messages[4] == {
        "role": "tool",
        "tool_call_id": "b",
        "content": "Not run: the run stopped before this call.",
    }
    assert messages[5]["role"] == "user"
    assert "stopped (repeated_call)" in messages[5]["content"]
    assert len(session.messages) == 4  # the saved copy isn't changed


def test_loop_reports_every_step_and_the_end(tmp_path):
    seen: list[tuple[str, int]] = []
    read = reply(tool_calls=[tool_call("read_file", {"path": "a.py"})])
    finish = reply(tool_calls=[tool_call("finish", {"summary": "ok"})])
    run_agent(
        "t",
        FakeClient([read, read, finish]),
        make_approver(tmp_path),
        AgentConfig(max_repeated_calls=5),
        tmp_path / "repo",
        print_fn=lambda text: None,
        on_step=lambda result: seen.append((result.stop_reason, result.steps)),
    )
    assert seen == [("running", 1), ("running", 2), ("finished", 3)]


def test_resumed_loop_continues_the_saved_conversation(tmp_path):
    history = [
        {"role": "system", "content": "old system prompt"},
        {"role": "user", "content": "old task"},
        {"role": "user", "content": "carry on"},
    ]
    finish = reply(tool_calls=[tool_call("finish", {"summary": "ok"})])
    client = FakeClient([finish])
    run_agent(
        "ignored",
        client,
        make_approver(tmp_path),
        AgentConfig(),
        tmp_path / "repo",
        print_fn=lambda text: None,
        history=history,
    )
    assert client.calls[0]["messages"] == history


def test_session_files_are_private(tmp_path):
    folder = tmp_path / "s"
    folder.mkdir(mode=0o755)  # an existing, readable folder gets tightened too
    session = sessions.new_session("t", tmp_path)
    sessions.save(session, folder)
    (folder / f"{session.id}.tmp").write_text("stale")  # left over from a crash
    sessions.save(session, folder)
    assert folder.stat().st_mode & 0o777 == 0o700
    assert (folder / f"{session.id}.json").stat().st_mode & 0o777 == 0o600
    assert not (folder / f"{session.id}.tmp").exists()
