# Persistent sessions: every agent run is saved as JSON after each step, so
# a crash or a stop condition doesn't lose the work, and a run that didn't
# finish can be picked up again with `run --resume <id>`.

import json
import os
import re
import secrets
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path


# What new_session() makes: date-time-4 hex digits, like 20261025-193012-a3f9.
# Only ids in this exact shape are ever turned into a file name.
SESSION_ID = re.compile(r"\d{8}-\d{6}-[0-9a-f]{4}")


class SessionError(Exception):
    pass


@dataclass
class Session:
    id: str
    task: str
    workspace: str
    created: str
    updated: str = ""
    steps: int = 0
    tokens: int = 0
    stop_reason: str = "running"  # "running" until the run stops
    messages: list[dict] = field(default_factory=list)


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_session(task: str, workspace: Path) -> Session:
    # Ids sort by time and stay short enough to type
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    session_id = f"{stamp}-{secrets.token_hex(2)}"
    return Session(id=session_id, task=task, workspace=str(workspace.resolve()), created=now())


def save(session: Session, sessions_dir: Path) -> None:
    # Written to a temp file first and then renamed, so a crash mid-write
    # never leaves a half-written session behind. Sessions hold file contents
    # and command output, so only the owner can read the folder and files.
    if not SESSION_ID.fullmatch(session.id):
        raise SessionError(f"bad session id {session.id!r}")
    session.updated = now()
    sessions_dir.mkdir(parents=True, exist_ok=True)
    sessions_dir.chmod(0o700)  # mkdir's mode doesn't apply to a folder that already exists
    path = sessions_dir / f"{session.id}.json"
    tmp = path.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)  # left over from a crash
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as file:
        file.write(json.dumps(asdict(session), indent=2))
    tmp.replace(path)


def load(session_id: str, sessions_dir: Path) -> Session:
    # The id comes from the command line, so make sure it names a file in
    # the sessions folder and nothing else
    path = sessions_dir / f"{session_id}.json"
    if not SESSION_ID.fullmatch(session_id) or not path.is_file():
        raise SessionError(f"no session {session_id!r} in {sessions_dir}")
    try:
        session = Session(**json.loads(path.read_text()))
    except (ValueError, TypeError) as e:
        raise SessionError(f"session {session_id} can't be read: {e}")
    # A file copied or edited by hand could claim to be another session,
    # and resuming it would then save over that one
    if session.id != session_id:
        raise SessionError(f"session file {path.name} holds id {session.id!r}")
    return session


def list_sessions(sessions_dir: Path) -> list[Session]:
    # Oldest first (to the second). Files with an odd name, that don't
    # parse, or whose id doesn't match the name are skipped
    sessions = []
    for path in sorted(sessions_dir.glob("*.json")):
        if not SESSION_ID.fullmatch(path.stem):
            continue
        try:
            session = Session(**json.loads(path.read_text()))
        except (ValueError, TypeError):
            continue
        if session.id == path.stem:
            sessions.append(session)
    return sessions


def resume_messages(session: Session) -> list[dict]:
    # The saved conversation, ready to continue. A run can stop in the middle
    # of a reply (repeated call, too many errors), leaving tool calls without
    # results, which the API won't accept, so those get a "not run" result.
    messages = [dict(message) for message in session.messages]
    answered = {m.get("tool_call_id") for m in messages if m["role"] == "tool"}
    # Only tool results can come after the last assistant message, so the
    # missing ones go at the end
    last = next((m for m in reversed(messages) if m["role"] == "assistant"), {})
    for call in last.get("tool_calls") or []:
        if call.get("id") not in answered:
            result = "Not run: the run stopped before this call."
            messages.append({"role": "tool", "tool_call_id": call.get("id"), "content": result})
    messages.append(
        {
            "role": "user",
            "content": f"The run stopped ({session.stop_reason}) before the task was done. "
            "Carry on with the task from where you left off.",
        }
    )
    return messages
