# The permission policy: hard limits on paths and commands, checked before
# the approver in every mode, auto included. A policy deny is final, no rule
# or human "y" can override it.
#
# It's a denylist, not a sandbox. A command like `python -c "..."` can still
# do anything Python can, so unattended runs should also use approval rules
# that only allow known commands.

import shlex
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path, PurePosixPath

from assistant.client import ToolCall
from assistant.config import PolicyConfig
from assistant.pair.context import ContextError, resolve_in_root


@dataclass
class Decision:
    action: str  # "allow" or "deny"
    reason: str
    rule: str | None = None  # the rule that matched, written out as text
    by: str = "rule"  # who decided: policy, rule, human, auto or unattended


class Policy:
    def __init__(self, config: PolicyConfig, workspace: Path):
        self.config = config
        self.workspace = workspace.resolve()

    def check(self, call: ToolCall) -> Decision | None:
        # A deny decision, or None when the policy has no objection and the
        # approver gets to decide. Calls with broken arguments never run, so
        # there's nothing to check.
        if not isinstance(call.arguments, dict):
            return None
        if call.name in ("read_file", "write_file"):
            return self._check_path(call.name, str(call.arguments.get("path", "")))
        if call.name == "run_command":
            return self._check_command(str(call.arguments.get("command", "")))
        return None

    def relative_path(self, path: str) -> str | None:
        # The file the tools would really touch, as a root-relative POSIX path
        # with symlinks followed. None if that lands outside the workspace.
        try:
            full = resolve_in_root(self.workspace, path)
        except ContextError:
            return None
        return full.relative_to(self.workspace).as_posix()

    def _check_path(self, tool: str, path: str) -> Decision | None:
        rel = self.relative_path(path)
        if rel is None:
            return deny(f"{path} is outside the workspace", "path must be inside the workspace")
        pattern = find_match(rel, self.config.secret_paths)
        if pattern:
            return deny(
                f"{rel} looks like a secret, which can't be read or written",
                f"secret_paths {pattern!r}",
            )
        if tool == "write_file":
            pattern = find_match(rel, self.config.protected_paths)
            if pattern:
                reason = f"{rel} is protected and can't be written"
                return deny(reason, f"protected_paths {pattern!r}")
        return None

    def _check_command(self, command: str) -> Decision | None:
        try:
            words = shlex.split(command)
        except ValueError:
            return None  # the tool reports the parse error and runs nothing
        names = [PurePosixPath(word).name.lower() for word in words]
        for blocked in self.config.blocked_commands:
            if contains_run(names, blocked.lower().split()):
                return deny(f"{blocked!r} is not allowed", f"blocked_commands {blocked!r}")
        # Global options before the subcommand would get around the checks
        # above (`git -C . config`, `git --no-pager push`), and `-c` sets any
        # config value inline. The agent never needs them.
        for i, name in enumerate(names[:-1]):
            if name == "git" and words[i + 1].startswith("-"):
                return deny("git options before the subcommand are not allowed", "git options")

        # We can't tell whether a command reads or writes the files it names,
        # so naming a secret or protected path is enough to block it. Values
        # in options like --file=.env are checked too.
        paths = self.config.secret_paths + self.config.protected_paths
        for word in words:
            for part in word.split("="):
                pattern = find_match(part, paths)
                if pattern:
                    return deny(
                        f"the command touches {part}, which is off limits",
                        f"path pattern {pattern!r}",
                    )
        return None


def deny(reason: str, rule: str) -> Decision:
    reason = f"blocked by the permission policy: {reason}"
    return Decision("deny", reason, rule=f"policy: {rule}", by="policy")


def find_match(path: str, patterns: list[str]) -> str | None:
    # Returns the first pattern that matches the path, ignoring case. Without
    # a slash a pattern is checked against each part of the path, with one
    # it's checked against the whole path.
    path = path.lower()
    parts = PurePosixPath(path).parts
    for pattern in patterns:
        lowered = pattern.lower()
        if "/" in lowered:
            hit = fnmatchcase(path, lowered)
        else:
            hit = any(fnmatchcase(part, lowered) for part in parts)
        if hit:
            return pattern
    return None


def contains_run(words: list[str], run: list[str]) -> bool:
    # True if `run` appears in `words` as consecutive items, so "git config"
    # matches `git config user.name x` but not `git status`.
    size = len(run)
    return any(words[i : i + size] == run for i in range(len(words) - size + 1))
