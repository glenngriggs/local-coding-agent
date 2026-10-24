# A small client for OpenAI-compatible Chat Completions servers (Ollama here).
# It sends messages and tool schemas, parses tool calls, and keeps a running
# count of tokens and cost so a session can't run past its budget.

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any

import requests

from assistant.config import ModelConfig


class ClientError(Exception):
    pass


class BudgetExceeded(Exception):
    pass


@dataclass
class ToolCall:
    id: str
    name: str
    # A dict when the model sent valid JSON, otherwise the raw string so the
    # agent can tell the model its arguments didn't parse.
    arguments: dict | str


@dataclass
class ChatResult:
    message: dict  # assistant message, ready to append to the conversation
    content: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_seconds: float = 0.0


# Some servers put the model's reasoning inline instead of in a separate field.
THINK_BLOCK = re.compile(r"<think>.*?</think>", re.DOTALL)


class ChatClient:
    def __init__(self, config: ModelConfig):
        self.config = config
        self.url = f"{config.endpoint.rstrip('/')}/chat/completions"
        self.total_tokens = 0

    @property
    def cost(self) -> float:
        return self.total_tokens / 1_000_000 * self.config.price_per_million_tokens

    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> ChatResult:
        if self.total_tokens >= self.config.budget_tokens:
            raise BudgetExceeded(
                f"token budget used up ({self.total_tokens}/{self.config.budget_tokens})"
            )

        payload: dict[str, Any] = {
            "model": self.config.name,
            "messages": messages,
            "temperature": self.config.temperature,
        }
        if tools:
            payload["tools"] = tools
        if self.config.reasoning_effort is not None:
            payload["reasoning_effort"] = self.config.reasoning_effort

        start = time.monotonic()
        response = self._post(payload)
        latency = time.monotonic() - start

        if response.status_code != 200:
            raise ClientError(
                f"model server returned {response.status_code}: {response.text[:500]}"
            )
        result = _parse_response(response)
        result.latency_seconds = latency
        self.total_tokens += result.prompt_tokens + result.completion_tokens
        return result

    def _post(self, payload: dict) -> requests.Response:
        # No retries: a local server that's down won't come back in a second,
        # and the agent loop already handles errors.
        try:
            return requests.post(
                self.url,
                json=payload,
                headers={"Authorization": f"Bearer {self.config.api_key}"},
                timeout=self.config.timeout_seconds,
            )
        except requests.Timeout:
            raise ClientError(f"model call timed out after {self.config.timeout_seconds}s")
        except requests.RequestException as e:
            raise ClientError(f"could not reach model server at {self.url}: {e}")


def _parse_response(response: requests.Response) -> ChatResult:
    try:
        data = response.json()
        raw_message = data["choices"][0]["message"]
        raw_calls = raw_message.get("tool_calls") or []
        tool_calls = [_parse_tool_call(call, i) for i, call in enumerate(raw_calls)]
        content = THINK_BLOCK.sub("", raw_message.get("content") or "").strip()
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        raise ClientError(f"malformed response from model server: {response.text[:500]}")

    # Keep only what the conversation needs. Ollama also returns a separate
    # "reasoning" field, which we don't send back to the model.
    message: dict[str, Any] = {"role": "assistant", "content": content}
    if raw_calls:
        message["tool_calls"] = raw_calls

    usage = data.get("usage") or {}
    return ChatResult(
        message=message,
        content=content,
        tool_calls=tool_calls,
        prompt_tokens=usage.get("prompt_tokens", 0),
        completion_tokens=usage.get("completion_tokens", 0),
    )


def _parse_tool_call(raw: dict, index: int) -> ToolCall:
    function = raw["function"]
    arguments = function.get("arguments") or {}
    # The spec says arguments is a JSON string, but some servers send a dict.
    # If the string isn't a JSON object we keep it raw for the agent to report.
    if isinstance(arguments, str):
        try:
            parsed = json.loads(arguments)
        except json.JSONDecodeError:
            parsed = None
        if isinstance(parsed, dict):
            arguments = parsed
    return ToolCall(id=raw.get("id") or f"call_{index}", name=function["name"], arguments=arguments)
