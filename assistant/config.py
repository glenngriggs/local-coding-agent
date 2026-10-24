# Loads config.yaml into small dataclasses and checks it up front, so a typo
# fails at startup with a clear message instead of halfway through a run.

from dataclasses import MISSING, dataclass, field, fields
from pathlib import Path
from typing import Any, get_origin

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


@dataclass
class AgentConfig:
    max_steps: int = 30
    max_seconds: float = 600
    max_consecutive_errors: int = 3
    max_repeated_calls: int = 3


@dataclass
class ApprovalConfig:
    mode: str = "ask"
    log_path: str = ".assistant/decisions.jsonl"
    rules: list[dict] = field(default_factory=list)


@dataclass
class Config:
    model: ModelConfig
    agent: AgentConfig
    approval: ApprovalConfig
    # The whole parsed file, so later sections (policy, compaction, ...) can
    # read their own keys without a dataclass for each one yet.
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
        raw=raw,
    )
    _check_approval(config.approval)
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
            expected = getattr(get_origin(f.type) or f.type, "__name__", str(f.type))
            raise ConfigError(
                f"'{name}.{key}' should be {expected}, got {type(value).__name__}: {value!r}"
            )
        values[key] = float(value) if f.type is float else value
    return cls(**values)


def _has_type(value: Any, expected: type) -> bool:
    expected = get_origin(expected) or expected
    # bool is a subclass of int in Python, but `max_steps: true` is still a mistake
    if isinstance(value, bool) and expected is not bool:
        return False
    if expected is float:
        return isinstance(value, (int, float))
    return isinstance(value, expected)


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
