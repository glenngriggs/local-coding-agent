# The files the user has added to the chat. We only keep their paths and read
# them again on every turn, so the model always sees what's on disk right now.

from pathlib import Path
from typing import Callable


class ContextError(Exception):
    pass


def resolve_in_root(root: Path, path: str) -> Path:
    # Turns a user or model supplied path into an absolute one, refusing
    # anything that lands outside the repo (../, absolute paths, symlinks out).
    root = root.resolve()
    full = (root / path).resolve()
    if not full.is_relative_to(root):
        raise ContextError(f"{path} is outside the repo root")
    return full


class FileContext:
    def __init__(self, root: Path, warn: Callable[[str], None] = print):
        self.root = root.resolve()
        self.files: list[str] = []  # paths relative to root, in the order added
        self.warn = warn

    def add(self, path: str) -> str:
        full = resolve_in_root(self.root, path)
        if not full.is_file():
            raise ContextError(f"{path} does not exist or is not a file")
        rel = full.relative_to(self.root).as_posix()
        if rel in self.files:
            return f"{rel} is already in the chat"
        self.files.append(rel)
        return f"Added {rel}"

    def drop(self, path: str) -> str:
        full = resolve_in_root(self.root, path)
        rel = full.relative_to(self.root).as_posix()
        if rel not in self.files:
            raise ContextError(f"{rel} is not in the chat")
        self.files.remove(rel)
        return f"Dropped {rel}"

    def build_message(self) -> str:
        # Empty string when nothing is added, so callers can skip it
        if not self.files:
            return ""
        parts = ["Files in the chat (current contents):"]
        for rel in list(self.files):
            # Checked again every turn: a file that was fine when added could
            # since have been swapped for a symlink to something outside.
            try:
                full = resolve_in_root(self.root, rel)
            except ContextError:
                self.files.remove(rel)
                self.warn(f"Dropped {rel} from the chat: it now points outside the repo")
                continue
            if full.is_file():
                parts.append(f"{rel}\n```\n{full.read_text()}\n```")
            else:
                parts.append(f"{rel}\n(this file no longer exists)")
        return "\n\n".join(parts)
