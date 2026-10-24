# A stand-in for ChatClient that returns scripted replies, so tests can drive
# the REPL and agent loop without a model server.

import copy
import json

from assistant.client import ChatResult, ToolCall


def reply(
    content: str = "", tool_calls: list[ToolCall] | None = None, tokens: int = 10
) -> ChatResult:
    # Builds a ChatResult the same way the real client would.
    tool_calls = tool_calls or []
    message = {"role": "assistant", "content": content}
    if tool_calls:
        message["tool_calls"] = [
            {
                "id": c.id,
                "type": "function",
                "function": {"name": c.name, "arguments": _as_json(c.arguments)},
            }
            for c in tool_calls
        ]
    return ChatResult(
        message=message,
        content=content,
        tool_calls=tool_calls,
        prompt_tokens=tokens,
        completion_tokens=tokens,
        latency_seconds=0.01,
    )


def _as_json(arguments: dict | str) -> str:
    # Real servers send arguments as a JSON string, so the history should too
    return arguments if isinstance(arguments, str) else json.dumps(arguments)


def tool_call(name: str, arguments: dict | str, call_id: str = "call_1") -> ToolCall:
    return ToolCall(id=call_id, name=name, arguments=arguments)


class FakeClient:
    # Each scripted item is either a ChatResult to return or an exception to
    # raise (for example BudgetExceeded). Every call is recorded for asserts.
    def __init__(self, script: list[ChatResult | Exception]):
        self.script = list(script)
        self.calls: list[dict] = []
        self.total_tokens = 0
        self.cost = 0.0

    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> ChatResult:
        # Copy so later changes to the conversation don't rewrite history here
        self.calls.append({"messages": copy.deepcopy(messages), "tools": tools})
        if not self.script:
            raise AssertionError("FakeClient ran out of scripted replies")
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        self.total_tokens += item.prompt_tokens + item.completion_tokens
        return item
