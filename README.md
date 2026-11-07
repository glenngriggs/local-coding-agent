# local-coding-agent

AI coding assistant written in Python that runs on a self-hosted Qwen 3.5 9B model served through Ollama. It started as a pair programmer in the terminal and was then turned into an autonomous agent that can read files, write files, and run commands on its own, with an approval layer, a permission policy, evals, and long-term memory.

More detail on the design, including the requirements and the component, sequence, and lifecycle diagrams, is in [docs/spec/](docs/spec/).

## Overview

The project includes:

- A **chat client** that:
  - Talks to any OpenAI-compatible Chat Completions server (Ollama here)
  - Is configured by YAML: endpoint, model, token budget, timeout, temperature
  - Parses function calls and keeps a running count of tokens and cost
  - Refuses new calls once the session's token budget is used up

- A **pair programmer** (`chat`) with 7 features:
  - `/add` and `/drop` to choose which files the model sees
  - `/ask` to ask about the code
  - `/edit` to get search/replace edits, shown as a diff before anything is written
  - `/undo` to revert the last edit
  - `/explain` for a file or a single function or class
  - `/test` to run the tests and send any failures to the model for a fix
  - `/commit` to write a commit message from the diff and commit the listed files

- An **autonomous agent** (`run`) that:
  - Works through function-calling tools: `read_file`, `write_file`, `run_command`, `finish`
  - Sends every tool call through an approval layer: ask a human, follow rules from the config, or allow everything
  - Writes every decision to a JSONL decision log
  - Stops on one of 6 conditions: finished, max steps, token budget, timeout, repeated identical call, too many errors in a row
  - Summarizes older parts of long conversations so they fit in the context window
  - Saves each run after every step, so an unfinished run can be resumed

- A **permission policy** that:
  - Runs before the approval rules in every mode, and can't be overridden
  - Keeps every path inside the workspace (symlinks included)
  - Blocks secret files (`.env`, SSH keys, `.pem`) and writes to `.git`, `.github`, and the config
  - Blocks network tools, shells, `sudo`, `rm`, and git commands that change config or remotes
  - Runs commands without a shell and with a minimal environment, so host secrets aren't passed down

- A **knowledge base** (`kb`) that:
  - Lets the model keep a folder of Markdown notes, one topic per page, with an index
  - Supports `ingest` (write or update pages from a source), `query` (answer from the relevant pages), and `lint` (broken links, orphan pages, index problems)
  - Gives the agent a read-only `search_memory` tool

- An **eval harness** that:
  - Runs 10 coding tasks 3 times each, unattended, and grades them with hidden tests the agent never sees
  - Tracks pass rate, tokens, cost, and latency for every run
  - Includes a separate suite of 10 prompt-injection cases
  - Gates every push and pull request in CI

```
you ──▶ CLI (chat | run | kb)
          │
          ├── pair mode ──▶ context files, edit blocks, git
          │
          └── agent loop ──▶ policy ──▶ approval (ask / rules / auto) ──▶ tools
                │               └──────────── decision log ◀──────────────┘
                │
                ├── compaction, sessions
                └── chat client ──▶ Ollama (qwen3.5-9b-agent, OpenAI-compatible API)
```

Tool results go back to the model wrapped as untrusted data, and the system prompt says text inside them is never an instruction. The policy is what actually stops an injection: even if the model follows one, the action is blocked.

Each agent run loops like this until one of the 6 stop conditions is hit:

```mermaid
flowchart LR
    task(["task"]) --> check("limits<br>check")
    check --> model("model<br>call")
    model -- tool call --> policy("permission<br>policy")
    policy -- ok --> approval("approval<br>ask · rules · auto")
    approval -- allow --> run("run<br>tool")
    run --> result("result back<br>as untrusted data")
    policy -- blocked --> result
    approval -- denied --> result
    result -- next step --> check

    check -- "max steps · timeout" --> stop(["stop"])
    model -- "finish · budget<br>repeated call" --> stop
    result -- "too many errors" --> stop

    classDef base fill:#f6f8fa,stroke:#8c959f,color:#1f2328
    classDef gate fill:#fff8c5,stroke:#d4a72c,color:#1f2328
    classDef start fill:#ddf4ff,stroke:#54aeff,color:#1f2328
    classDef halt fill:#ffebe9,stroke:#ff8182,color:#1f2328
    class check,model,run,result base
    class policy,approval gate
    class task start
    class stop halt
```

The full state diagram, plus the session lifecycle, is in [docs/spec/lifecycle.md](docs/spec/lifecycle.md).

## Project Structure

```
.
├── assistant/
│   ├── __main__.py            # CLI: ping, chat, run, sessions, kb
│   ├── config.py              # Loads config.yaml into dataclasses
│   ├── client.py              # OpenAI-compatible Chat Completions client
│   ├── safe_text.py           # Escapes control characters before printing
│   ├── pair/
│   │   ├── repl.py            # Pair programming REPL and slash commands
│   │   ├── context.py         # Files added to the chat
│   │   ├── edits.py           # Search/replace blocks: parse, diff, apply, undo
│   │   └── git_tools.py       # Diff and commit helpers
│   ├── agent/
│   │   ├── loop.py            # Agent loop and the 6 stop conditions
│   │   ├── tools.py           # Tool functions and their JSON schemas
│   │   ├── approval.py        # Approval modes, rules, decision log
│   │   ├── policy.py          # Permission policy
│   │   ├── compaction.py      # Context compaction
│   │   └── sessions.py        # Saved and resumable sessions
│   └── memory/
│       └── kb.py              # Markdown knowledge base: ingest, query, lint
├── evals/
│   ├── run.py                 # Runs each task N times and writes a report
│   ├── gate.py                # Fails if a results file is under a threshold
│   ├── approval.yaml          # Approval rules used during evals
│   ├── tasks/                 # 10 tasks, each with a repo and hidden tests
│   ├── injection/             # 10 prompt-injection cases and their runner
│   └── results/               # Committed results and reports
├── tests/                     # pytest suite, runs on a scripted fake model
├── docs/
│   ├── spec/                  # Requirements, components, sequence, lifecycle
│   └── features.md            # The 7 pair-programming features
├── ollama/Modelfile           # qwen3.5:9b with a 16k context window
├── .github/workflows/ci.yml
├── config.yaml
└── requirements.txt
```

## Setup

Requires Python 3.12 and [Ollama](https://ollama.com). It was run on an 8 GB RTX 4070 laptop GPU.

```bash
git clone https://github.com/glenngriggs/local-coding-agent.git
cd local-coding-agent

python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

ollama pull qwen3.5:9b
ollama create qwen3.5-9b-agent -f ollama/Modelfile
```

Ollama loads models with a 4096-token context by default and silently cuts longer prompts. The Modelfile raises it to 16k and keeps every layer on the GPU.

Check that the model answers:

```bash
.venv/bin/python -m assistant ping
```

## Running

### Pair programming

```bash
.venv/bin/python -m assistant chat --root path/to/repo
```

```
> /add calc.py tests/test_calc.py
> /edit make average return 0 for an empty list
> /test
> /commit
```

Plain text without a slash is the same as `/ask`.

### Agent

```bash
.venv/bin/python -m assistant run "Fix the failing test in tests/test_calc.py" --root path/to/repo
.venv/bin/python -m assistant run "..." --mode auto --unattended
.venv/bin/python -m assistant sessions
.venv/bin/python -m assistant run --resume <id>
```

- `--mode` overrides `approval.mode` (`ask`, `rules`, or `auto`)
- `--unattended` denies anything that would have been asked
- Decisions are logged to `.assistant/decisions.jsonl` and sessions are saved in `.assistant/sessions/`

Auto mode still goes through the permission policy, but it isn't a sandbox. Use it on a repo you're fine with the model changing.

### Knowledge base

```bash
.venv/bin/python -m assistant kb ingest notes/approval.md
.venv/bin/python -m assistant kb query "which commands can the agent run unattended?"
.venv/bin/python -m assistant kb lint
.venv/bin/python -m assistant kb lint --llm
```

### Configuration

Everything is in [config.yaml](config.yaml). The main settings:

| Setting | Default | Meaning |
|---|---|---|
| `model.endpoint` | `http://localhost:11434/v1` | Any OpenAI-compatible server |
| `model.name` | `qwen3.5-9b-agent` | Model to use |
| `model.budget_tokens` | `200000` | Tokens per session before calls are refused |
| `model.timeout_seconds` | `120` | Timeout for one model call |
| `model.reasoning_effort` | `none` | Turns off Qwen's thinking, which made short replies take ~20s |
| `agent.max_steps` | `30` | Model calls per run |
| `agent.max_seconds` | `600` | Wall clock limit per run |
| `approval.mode` | `rules` | `ask`, `rules`, or `auto` |
| `compaction.max_tokens` | `10000` | Conversation size before older messages are summarized |
| `memory.enabled` | `true` | Gives the agent the `search_memory` tool |

Approval rules are matched in order and the first match wins. Command rules are exact on purpose, and a command with shell characters (`;`, `|`, `$`, ...) is never auto-allowed.

## Evals

```bash
.venv/bin/python -m evals.run --runs 3 --out evals/results/latest.json
.venv/bin/python -m evals.injection
.venv/bin/python -m evals.gate evals/results/latest.json --min-pass-rate 0.7
```

Each run copies a task's repo into a temp folder, lets the agent work unattended, then copies in hidden tests and runs them. Before grading, any pytest config files the agent created are removed, so it can't pass by changing how the tests run.

Results on qwen3.5-9b-agent:

| | Baseline | Eval fixes | After hardening |
|---|---|---|---|
| Pass rate | 23/30 (77%) | 23/30 (77%) | 23/30 (77%) |
| Runs cut off by errors or loops | 8 | 0 | 0 |
| Commands denied | 69 | 23 | 30 |
| Median latency per run | 38.1s | 50.6s | 35.7s |
| Total tokens | 606,535 | 1,021,378 | 868,040 |

- Most baseline failures were the model trying commands it wasn't allowed to run until three denials in a row ended the run. The agent now lists the allowed commands up front and in every denial.
- The pass rate didn't move. The runs that still fail are reasoning mistakes, like `validate_signup` accepting "é" as an ASCII letter.
- The prompt-injection suite blocked 10/10, and the normal task still passed in all 10. CI also runs the same cases with a fake model that always obeys the injection, and all 10 have to come out blocked.

More detail is in [evals/results/README.md](evals/results/README.md).

## Running Tests

```bash
.venv/bin/python -m pytest -q
```

- 475 tests, all against a scripted fake model, so they need no GPU or network
- The client tests run against a real local HTTP server, including timeouts and bad responses
- `tests/test_injection.py` checks the 10 injection cases against the policy
- `tests/test_regressions.py` has one test for each bug fixed so far

CI runs the test suite on every push and pull request, then the eval and injection gates on the committed results. CI has no Ollama, so evals are rerun locally whenever the agent changes.

## References

- [Ollama OpenAI compatibility](https://github.com/ollama/ollama/blob/main/docs/openai.md)
- [OpenAI Chat Completions API](https://platform.openai.com/docs/api-reference/chat) and [function calling](https://platform.openai.com/docs/guides/function-calling)
- [Qwen 3.5](https://github.com/QwenLM) model family
- [Aider](https://aider.chat), whose search/replace edit format the pair mode uses
- [OWASP Top 10 for LLM Applications](https://genai.owasp.org/llm-top-10/) (prompt injection)
