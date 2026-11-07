from pathlib import Path

import pytest

from assistant.config import ConfigError, PolicyConfig, load_config

REPO_ROOT = Path(__file__).resolve().parent.parent

VALID = """
model:
  endpoint: http://localhost:11434/v1
  name: qwen3.5:9b
  temperature: 0
  budget_tokens: 5000
agent:
  max_steps: 5
approval:
  mode: rules
  rules:
    - {tool: read_file, match: "*", action: allow}
policy:
  secret_paths: [".env"]
compaction:
  max_tokens: 1000
memory:
  path: kb
  enabled: true
extras:
  note: kept
"""


def write_config(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "config.yaml"
    path.write_text(text)
    return path


def test_loads_valid_config(tmp_path):
    config = load_config(write_config(tmp_path, VALID))
    assert config.model.name == "qwen3.5:9b"
    assert config.model.temperature == 0.0
    assert isinstance(config.model.temperature, float)
    assert config.model.budget_tokens == 5000
    assert config.agent.max_steps == 5
    assert config.agent.max_seconds == 600  # default
    assert config.approval.rules[0]["action"] == "allow"
    assert config.model.reasoning_effort is None  # not sent unless set
    assert config.pair.test_command == "pytest -q"  # default


def test_keeps_unknown_sections_in_raw(tmp_path):
    config = load_config(write_config(tmp_path, VALID))
    assert config.raw["extras"]["note"] == "kept"


def test_memory_section(tmp_path):
    config = load_config(write_config(tmp_path, VALID))
    assert (config.memory.path, config.memory.enabled) == ("kb", True)
    text = VALID.split("memory:")[0]
    assert load_config(write_config(tmp_path, text)).memory.enabled is False  # off by default


def test_compaction_and_sessions_sections(tmp_path):
    config = load_config(write_config(tmp_path, VALID))
    assert config.compaction.max_tokens == 1000
    assert config.compaction.keep_last == 10  # default
    assert config.sessions.dir == ".assistant/sessions"


def test_compaction_limits_must_be_positive(tmp_path):
    path = write_config(tmp_path, VALID.replace("max_tokens: 1000", "max_tokens: 0"))
    with pytest.raises(ConfigError, match="compaction"):
        load_config(path)


def test_policy_section(tmp_path):
    policy = load_config(write_config(tmp_path, VALID)).policy
    assert policy.secret_paths == [".env"]
    assert ".git" in policy.protected_paths  # not set, so the default


def test_policy_defaults_apply_without_the_section(tmp_path):
    text = VALID.split("policy:")[0]
    assert load_config(write_config(tmp_path, text)).policy == PolicyConfig()


def test_repo_config_policy_matches_the_defaults():
    # So deleting the section from config.yaml doesn't quietly loosen anything
    assert load_config(REPO_ROOT / "config.yaml").policy == PolicyConfig()


@pytest.mark.parametrize("value", ["[.env, 3]", '[""]', ".env"])
def test_bad_policy_list(tmp_path, value):
    path = write_config(tmp_path, VALID.replace('secret_paths: [".env"]', f"secret_paths: {value}"))
    with pytest.raises(ConfigError, match="policy.secret_paths"):
        load_config(path)


def test_repo_config_loads():
    config = load_config(REPO_ROOT / "config.yaml")
    assert config.model.endpoint.endswith("/v1")
    assert config.approval.mode == "rules"
    # YAML reads a bare `none` as the string "none" (only null and ~ are null),
    # which is the value Ollama expects to turn thinking off
    assert config.model.reasoning_effort == "none"
    assert config.pair.test_command.endswith("pytest -q")


def test_reasoning_effort_can_be_null(tmp_path):
    text = VALID.replace("budget_tokens: 5000", "budget_tokens: 5000\n  reasoning_effort: ~")
    config = load_config(write_config(tmp_path, text))
    assert config.model.reasoning_effort is None


def test_reasoning_effort_wrong_type(tmp_path):
    text = VALID.replace("budget_tokens: 5000", "budget_tokens: 5000\n  reasoning_effort: 3")
    with pytest.raises(ConfigError, match="should be str or null"):
        load_config(write_config(tmp_path, text))


def test_missing_required_field(tmp_path):
    path = write_config(tmp_path, "model:\n  endpoint: http://localhost:11434/v1\n")
    with pytest.raises(ConfigError, match="missing required field 'model.name'"):
        load_config(path)


def test_missing_model_section(tmp_path):
    path = write_config(tmp_path, "agent:\n  max_steps: 3\n")
    with pytest.raises(ConfigError, match="missing required section 'model'"):
        load_config(path)


def test_bad_type(tmp_path):
    path = write_config(tmp_path, VALID.replace("temperature: 0", "temperature: hot"))
    with pytest.raises(ConfigError, match="'model.temperature' should be float"):
        load_config(path)


def test_bool_is_not_an_int(tmp_path):
    path = write_config(tmp_path, VALID.replace("max_steps: 5", "max_steps: true"))
    with pytest.raises(ConfigError, match="'agent.max_steps' should be int"):
        load_config(path)


def test_unknown_key_is_reported(tmp_path):
    path = write_config(tmp_path, VALID.replace("max_steps: 5", "max_step: 5"))
    with pytest.raises(ConfigError, match="unknown key"):
        load_config(path)


def test_bad_approval_mode(tmp_path):
    path = write_config(tmp_path, VALID.replace("mode: rules", "mode: yolo"))
    with pytest.raises(ConfigError, match="approval.mode"):
        load_config(path)


def test_rule_without_action(tmp_path):
    path = write_config(tmp_path, VALID.replace(", action: allow", ""))
    with pytest.raises(ConfigError, match="approval rule 0"):
        load_config(path)


def test_missing_file(tmp_path):
    with pytest.raises(ConfigError, match="not found"):
        load_config(tmp_path / "nope.yaml")


def test_invalid_yaml(tmp_path):
    path = write_config(tmp_path, "model: [unclosed\n")
    with pytest.raises(ConfigError, match="could not parse"):
        load_config(path)
