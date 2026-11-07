# Loads config.yaml into small dataclasses and checks it up front, so a typo
# fails at startup with a clear message instead of halfway through a run.

from dataclasses import MISSING, dataclass, field, fields
from pathlib import Path
from types import NoneType, UnionType
from typing import Any, get_args, get_origin

import yaml


class ConfigError(Exception):
    pass


@dataclass
class ModelConfig:
    endpoint: str
    name: str
    api_key: str = "none"
    temperature: float = 0.2
    timeout_seconds: float = 120
    budget_tokens: int = 200_000
    price_per_million_tokens: float = 0.0
    # Sent as-is when set. None means leave it out of the request.
    reasoning_effort: str | None = None


@dataclass
class AgentConfig:
    max_steps: int = 30
    max_seconds: float = 600
    max_consecutive_errors: int = 3
    max_repeated_calls: int = 3
    command_timeout_seconds: float = 60


@dataclass
class ApprovalConfig:
    mode: str = "ask"
    log_path: str = ".assistant/decisions.jsonl"
    rules: list[dict] = field(default_factory=list)


@dataclass
class PolicyConfig:
    # Hard limits that no approval mode or human answer can override. These
    # defaults also apply when config.yaml has no policy section.
    # A pattern without a slash matches any part of a path, so ".git" also
    # covers sub/.git/config. A pattern with a slash matches the whole path
    # from the workspace root. Matching ignores case.
    protected_paths: list[str] = field(
        default_factory=lambda: [
            ".git", ".assistant", ".github", "config.yaml", ".gitconfig", ".config",
        ]
    )
    secret_paths: list[str] = field(
        default_factory=lambda: [
            ".env", ".env.*", ".ssh", "id_rsa*", "id_ed25519*", "id_ecdsa*",
            "*.pem", "*.key", ".netrc", ".pypirc", ".assistant",
        ]
    )
    # Programs (or program + subcommand, like "git config") that run_command
    # refuses wherever they appear in the command line.
    blocked_commands: list[str] = field(
        default_factory=lambda: [
            "curl", "wget", "ssh", "scp", "sftp", "rsync", "nc", "ncat", "netcat",
            "telnet", "ftp", "sudo", "su", "doas", "sh", "bash", "zsh", "dash",
            "rm", "git config", "git push", "git remote",
        ]
    )


@dataclass
class CompactionConfig:
    # When the conversation's estimated size (characters / 4) goes over
    # max_tokens, the older middle of it is replaced by a summary. The system
    # prompt, the task and the last keep_last messages always stay.
    max_tokens: int = 10_000
    keep_last: int = 10


@dataclass
class SessionsConfig:
    dir: str = ".assistant/sessions"


@dataclass
class PairConfig:
    test_command: str = "pytest -q"


@dataclass
class MemoryConfig:
    # The knowledge base folder, and whether the agent gets the
    # search_memory tool. The kb commands work either way.
    path: str = ".assistant/kb"
    enabled: bool = False


@dataclass
class Config:
    model: ModelConfig
    agent: AgentConfig
    approval: ApprovalConfig
    policy: PolicyConfig
    compaction: CompactionConfig
    sessions: SessionsConfig
    pair: PairConfig
    memory: MemoryConfig
    # The whole parsed file, kept for any section that doesn't have its
    # own dataclass yet.
    raw: dict[str, Any]


APPROVAL_MODES = ("ask", "rules", "auto")
RULE_ACTIONS = ("allow", "deny", "ask")


def load_config(path: str | Path = "config.yaml") -> Config:
    path = Path(path)
    try:
        raw = yaml.safe_load(path.read_text()) or {}
    except FileNotFoundError:
        raise ConfigError(f"config file not found: {path}")
    except yaml.YAMLError as e:
        raise ConfigError(f"could not parse {path}: {e}")
    if not isinstance(raw, dict):
        raise ConfigError(f"{path} should be a mapping of sections")
    if "model" not in raw:
        raise ConfigError("missing required section 'model'")

    config = Config(
        model=_build_section(ModelConfig, "model", raw.get("model")),
        agent=_build_section(AgentConfig, "agent", raw.get("agent")),
        approval=_build_section(ApprovalConfig, "approval", raw.get("approval")),
        policy=_build_section(PolicyConfig, "policy", raw.get("policy")),
        compaction=_build_section(CompactionConfig, "compaction", raw.get("compaction")),
        sessions=_build_section(SessionsConfig, "sessions", raw.get("sessions")),
        pair=_build_section(PairConfig, "pair", raw.get("pair")),
        memory=_build_section(MemoryConfig, "memory", raw.get("memory")),
        raw=raw,
    )
    _check_approval(config.approval)
    _check_policy(config.policy)
    if config.compaction.max_tokens < 1 or config.compaction.keep_last < 1:
        raise ConfigError("'compaction.max_tokens' and 'compaction.keep_last' should be at least 1")
    return config


def _build_section(cls: type, name: str, data: Any) -> Any:
    # Turns one YAML section into its dataclass, checking for missing keys,
    # unknown keys (usually typos) and wrong types along the way.
    data = data or {}
    if not isinstance(data, dict):
        raise ConfigError(f"section '{name}' should be a mapping")

    known = {f.name: f for f in fields(cls)}
    unknown = sorted(set(data) - set(known))
    if unknown:
        raise ConfigError(f"unknown key(s) in '{name}': {', '.join(unknown)}")

    values = {}
    for key, f in known.items():
        if key not in data:
            if f.default is MISSING and f.default_factory is MISSING:
                raise ConfigError(f"missing required field '{name}.{key}'")
            continue
        value = data[key]
        if not _has_type(value, f.type):
            got = f"{type(value).__name__}: {value!r}"
            raise ConfigError(f"'{name}.{key}' should be {_type_name(f.type)}, got {got}")
        values[key] = float(value) if f.type is float else value
    return cls(**values)


def _has_type(value: Any, expected: type) -> bool:
    # Optional fields like `str | None` accept any of their types
    if isinstance(expected, UnionType):
        return any(_has_type(value, option) for option in get_args(expected))
    expected = get_origin(expected) or expected
    # bool is a subclass of int in Python, but `max_steps: true` is still a mistake
    if isinstance(value, bool) and expected is not bool:
        return False
    if expected is float:
        return isinstance(value, (int, float))
    return isinstance(value, expected)


def _type_name(expected: type) -> str:
    if isinstance(expected, UnionType):
        return " or ".join(_type_name(option) for option in get_args(expected))
    if expected is NoneType:
        return "null"
    return getattr(get_origin(expected) or expected, "__name__", str(expected))


def _check_approval(approval: ApprovalConfig) -> None:
    if approval.mode not in APPROVAL_MODES:
        raise ConfigError(
            f"'approval.mode' should be one of {APPROVAL_MODES}, got {approval.mode!r}"
        )
    for i, rule in enumerate(approval.rules):
        if not isinstance(rule, dict) or "tool" not in rule:
            raise ConfigError(f"approval rule {i} needs a 'tool' key")
        if rule.get("action") not in RULE_ACTIONS:
            raise ConfigError(f"approval rule {i} needs an action in {RULE_ACTIONS}")


def _check_policy(policy: PolicyConfig) -> None:
    for f in fields(policy):
        if not all(isinstance(item, str) and item for item in getattr(policy, f.name)):
            raise ConfigError(f"'policy.{f.name}' should be a list of non-empty strings")
