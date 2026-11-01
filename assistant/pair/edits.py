# SEARCH/REPLACE edit blocks: parse them out of a model reply, work out the
# new file contents, show a diff, write the files, and put them back on /undo.
#
# A block looks like this (an empty SEARCH section creates a new file):
#
#   path/to/file.py
#   <<<<<<< SEARCH
#   old lines
#   =======
#   new lines
#   >>>>>>> REPLACE

import difflib
from dataclasses import dataclass
from pathlib import Path

from assistant.pair.context import ContextError, resolve_in_root

SEARCH_MARK = "<<<<<<< SEARCH"
DIVIDER = "======="
REPLACE_MARK = ">>>>>>> REPLACE"


class EditError(Exception):
    pass


@dataclass
class EditBlock:
    path: str
    search: str
    replace: str


@dataclass
class FileChange:
    path: Path  # absolute
    rel: str  # relative to the repo root, for messages and the diff
    old: str | None  # None when the edit creates the file
    new: str


def parse_blocks(text: str) -> list[EditBlock]:
    # Walks the reply line by line. Anything outside a block (explanations,
    # code fences) is ignored. Returns [] when the reply has no blocks at all.
    lines = text.splitlines()
    blocks = []
    i = 0
    while i < len(lines):
        if lines[i].strip() != SEARCH_MARK:
            i += 1
            continue
        number = len(blocks) + 1
        path = _path_before(lines, i)
        if not path:
            raise EditError(f"block {number} has no file path on the line before {SEARCH_MARK}")
        search, i = _read_until(lines, i + 1, DIVIDER, number, path)
        replace, i = _read_until(lines, i + 1, REPLACE_MARK, number, path)
        blocks.append(EditBlock(path=path, search=search, replace=replace))
        i += 1
    return blocks


def _path_before(lines: list[str], index: int) -> str:
    # The path is the closest non-empty line above the SEARCH marker, skipping
    # code fences. Models like to wrap it in backticks or bold, so strip those.
    for line in reversed(lines[:index]):
        line = line.strip()
        if not line or line.startswith("```"):
            continue
        return line.strip("`*: ")
    return ""


def _read_until(
    lines: list[str], start: int, marker: str, number: int, path: str
) -> tuple[str, int]:
    # Collects lines up to the marker. Returns the text and the marker's index.
    for i in range(start, len(lines)):
        if lines[i].strip() == marker:
            body = lines[start:i]
            return ("\n".join(body) + "\n" if body else ""), i
        if lines[i].strip() == SEARCH_MARK:
            break
    raise EditError(f"block {number} ({path}) is missing its {marker} line")


def plan_changes(root: Path, blocks: list[EditBlock]) -> list[FileChange]:
    # Works out every file's new contents without writing anything. If any
    # block fails, the whole edit fails, so we never apply half a change.
    changes: dict[str, FileChange] = {}
    for number, block in enumerate(blocks, start=1):
        try:
            full = resolve_in_root(root, block.path)
        except ContextError as e:
            raise EditError(f"block {number}: {e}")
        rel = full.relative_to(root.resolve()).as_posix()
        # Writing into .git could plant a hook that runs on the next commit.
        # Checked on the resolved path, and without case since some file
        # systems treat .GIT as the same folder.
        if ".git" in (part.lower() for part in Path(rel).parts):
            raise EditError(f"block {number}: {rel} is inside .git, which edits can't change")

        if rel not in changes:
            old = full.read_text() if full.is_file() else None
            changes[rel] = FileChange(path=full, rel=rel, old=old, new=old or "")
        change = changes[rel]
        change.new = _apply_block(change, block, number)
    return list(changes.values())


def _apply_block(change: FileChange, block: EditBlock, number: int) -> str:
    current = change.new
    if not block.search.strip():
        if current.strip():
            raise EditError(
                f"block {number} ({change.rel}): SEARCH is empty but the file already has "
                "content. Copy the lines to change into SEARCH."
            )
        return block.replace

    if block.search in current:
        return current.replace(block.search, block.replace, 1)
    # At the end of a file the newlines often don't line up: the file has no
    # trailing newline, or the model added a blank line after the last one.
    # Compare without trailing newlines there, and keep the file's own ending.
    body = current.rstrip("\n")
    ending = current[len(body) :]
    search = block.search.rstrip("\n")
    if search and body.endswith(search):
        return body[: -len(search)] + block.replace.rstrip("\n") + ending
    if change.old is None and not current:
        raise EditError(f"block {number}: {change.rel} does not exist")
    raise EditError(
        f"block {number} ({change.rel}): SEARCH text was not found in the file. "
        "It has to match the current file exactly, including indentation."
    )


def render_diff(changes: list[FileChange]) -> str:
    parts = []
    for change in changes:
        old_lines = (change.old or "").splitlines(keepends=True)
        new_lines = change.new.splitlines(keepends=True)
        before = f"a/{change.rel}" if change.old is not None else "/dev/null"
        diff = difflib.unified_diff(old_lines, new_lines, before, f"b/{change.rel}")
        # Make sure every diff line ends with a newline, even for files that don't
        parts.extend(line if line.endswith("\n") else line + "\n" for line in diff)
    return "".join(parts)


def apply_changes(changes: list[FileChange]) -> list[tuple[Path, str | None]]:
    # Writes the files and returns what was there before, for /undo
    backup = []
    for change in changes:
        backup.append((change.path, change.old))
        change.path.parent.mkdir(parents=True, exist_ok=True)
        change.path.write_text(change.new)
    return backup


def restore(backup: list[tuple[Path, str | None]]) -> None:
    # None means the edit created the file, so undoing it deletes the file
    for path, old in backup:
        if old is None:
            path.unlink(missing_ok=True)
        else:
            path.write_text(old)
