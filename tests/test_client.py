# Tests the real HTTP client against a tiny local server that plays the part
# of Ollama, including the ways a server can fail.

import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from assistant.client import BudgetExceeded, ChatClient, ClientError
from assistant.config import ModelConfig


class Handler(BaseHTTPRequestHandler):
    # Records each request, then answers with whatever the test set on the server.
    def do_POST(self):
        length = int(self.headers["Content-Length"])
        payload = json.loads(self.rfile.read(length))
        self.server.requests.append(
            {"path": self.path, "headers": dict(self.headers), "json": payload}
        )
        time.sleep(self.server.delay)
        body = self.server.body.encode()
        try:
            self.send_response(self.server.status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass  # the client gave up first (timeout test)

    def log_message(self, *args):
        pass


@pytest.fixture
def server():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    httpd.daemon_threads = True
    httpd.requests = []
    httpd.status = 200
    httpd.body = ""
    httpd.delay = 0
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd
    httpd.shutdown()
    httpd.server_close()


def make_client(httpd, **overrides) -> ChatClient:
    settings = {
        "endpoint": f"http://127.0.0.1:{httpd.server_port}/v1",
        "name": "test-model",
        "api_key": "secret",
        "temperature": 0.3,
        "timeout_seconds": 2,
    }
    settings.update(overrides)
    return ChatClient(ModelConfig(**settings))


def completion(message: dict, prompt_tokens: int = 12, completion_tokens: int = 5) -> str:
    return json.dumps(
        {
            "choices": [{"index": 0, "message": message}],
            "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens},
        }
    )


def test_success(server):
    server.body = completion({"role": "assistant", "content": "hello", "reasoning": "hmm"})
    client = make_client(server)

    result = client.chat([{"role": "user", "content": "hi"}])

    assert result.content == "hello"
    assert result.message == {"role": "assistant", "content": "hello"}
    assert result.tool_calls == []
    assert (result.prompt_tokens, result.completion_tokens) == (12, 5)
    assert result.latency_seconds > 0
    assert client.total_tokens == 17

    request = server.requests[0]
    assert request["path"] == "/v1/chat/completions"
    assert request["headers"]["Authorization"] == "Bearer secret"
    assert request["json"]["model"] == "test-model"
    assert request["json"]["temperature"] == 0.3
    assert request["json"]["messages"] == [{"role": "user", "content": "hi"}]
    assert "tools" not in request["json"]
    assert "reasoning_effort" not in request["json"]


def test_sends_reasoning_effort_when_set(server):
    server.body = completion({"role": "assistant", "content": "ok"})
    make_client(server, reasoning_effort="none").chat([{"role": "user", "content": "hi"}])
    assert server.requests[0]["json"]["reasoning_effort"] == "none"


def test_strips_inline_think_block(server):
    content = "<think>let me see</think>\n\nanswer"
    server.body = completion({"role": "assistant", "content": content})
    result = make_client(server).chat([{"role": "user", "content": "q"}])
    assert result.content == "answer"


def test_parses_tool_calls(server):
    raw_call = {
        "id": "call_abc",
        "type": "function",
        "function": {"name": "read_file", "arguments": '{"path": "src/app.py"}'},
    }
    server.body = completion({"role": "assistant", "content": "", "tool_calls": [raw_call]})
    tools = [{"type": "function", "function": {"name": "read_file", "parameters": {}}}]

    result = make_client(server).chat([{"role": "user", "content": "read it"}], tools=tools)

    assert len(result.tool_calls) == 1
    call = result.tool_calls[0]
    assert (call.id, call.name, call.arguments) == ("call_abc", "read_file", {"path": "src/app.py"})
    assert result.message["tool_calls"] == [raw_call]
    assert server.requests[0]["json"]["tools"] == tools


def test_bad_json_arguments_are_kept_raw(server):
    broken = '{"path": "a.py", '
    raw_call = {"id": "call_1", "function": {"name": "write_file", "arguments": broken}}
    server.body = completion({"role": "assistant", "content": "", "tool_calls": [raw_call]})

    result = make_client(server).chat([{"role": "user", "content": "x"}])

    assert result.tool_calls[0].arguments == broken


def test_non_200_includes_status_and_trimmed_body(server):
    server.status = 500
    server.body = "model exploded " + "x" * 2000
    with pytest.raises(ClientError, match="returned 500: model exploded") as error:
        make_client(server).chat([{"role": "user", "content": "x"}])
    assert len(str(error.value)) < 600


def test_body_that_is_not_json(server):
    server.body = "<html>oops</html>"
    with pytest.raises(ClientError, match="malformed response"):
        make_client(server).chat([{"role": "user", "content": "x"}])


def test_json_without_choices(server):
    server.body = json.dumps({"error": "nope"})
    with pytest.raises(ClientError, match="malformed response"):
        make_client(server).chat([{"role": "user", "content": "x"}])


def test_timeout(server):
    server.delay = 0.5
    server.body = completion({"role": "assistant", "content": "too late"})
    with pytest.raises(ClientError, match="timed out"):
        make_client(server, timeout_seconds=0.1).chat([{"role": "user", "content": "x"}])


def test_connection_refused():
    # Grab a free port and close it so nothing is listening there
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    client = ChatClient(ModelConfig(endpoint=f"http://127.0.0.1:{port}/v1", name="m"))
    with pytest.raises(ClientError, match="could not reach"):
        client.chat([{"role": "user", "content": "x"}])


def test_budget_exceeded(server):
    server.body = completion(
        {"role": "assistant", "content": "ok"}, prompt_tokens=10, completion_tokens=5
    )
    client = make_client(server, budget_tokens=15)

    client.chat([{"role": "user", "content": "first"}])
    with pytest.raises(BudgetExceeded):
        client.chat([{"role": "user", "content": "second"}])

    assert len(server.requests) == 1  # the second call never hit the server


def test_cost_estimate(server):
    server.body = completion(
        {"role": "assistant", "content": "ok"}, prompt_tokens=300_000, completion_tokens=200_000
    )
    client = make_client(server, budget_tokens=10_000_000, price_per_million_tokens=2.0)
    assert client.cost == 0.0

    client.chat([{"role": "user", "content": "x"}])

    assert client.cost == pytest.approx(1.0)
