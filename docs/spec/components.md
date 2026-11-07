# Components

```mermaid
flowchart LR
    CLI["CLI<br/>assistant/__main__.py"]
    Config["Config<br/>config.py"]
    Client["Chat client<br/>client.py"]
    Ollama[("Ollama<br/>qwen3.5:9b")]

    subgraph Pair["Pair mode (assistant/pair)"]
        REPL["REPL<br/>repl.py"]
        Context["File context<br/>context.py"]
        Edits["Edit blocks<br/>edits.py"]
        Git["Git helpers<br/>git_tools.py"]
    end

    subgraph Agent["Agent mode (assistant/agent)"]
        Loop["Agent loop<br/>loop.py"]
        Tools["Tools<br/>tools.py"]
        Approval["Approver<br/>approval.py"]
        Policy["Policy<br/>policy.py"]
        Compaction["Compaction<br/>compaction.py"]
        Sessions["Sessions<br/>sessions.py"]
    end

    KB["Knowledge base<br/>memory/kb.py"]
    Evals["Eval harness<br/>evals/run.py, gate.py"]
    Log[("Decision log<br/>.assistant/decisions.jsonl")]
    Workspace[("Workspace files")]

    CLI --> Config
    CLI --> REPL
    CLI --> Loop
    CLI --> KB
    CLI --> Sessions
    REPL --> Context
    REPL --> Edits
    REPL --> Git
    REPL --> Client
    Loop --> Client
    Loop --> Tools
    Loop --> Approval
    Loop --> Compaction
    Loop --> Sessions
    Approval --> Policy
    Approval --> Log
    Tools --> Workspace
    Edits --> Workspace
    KB --> Client
    Tools --> KB
    Evals --> Loop
    Client --> Ollama
```

## CLI

`python -m assistant` with subcommands (`ping`, `chat`, `run`, `kb`, `sessions`). It loads the
config, builds the client, and hands off to the right mode. No logic of its own beyond wiring.

## Config

Reads `config.yaml` into small dataclasses (`model`, `agent`, `approval`, `policy`, `compaction`,
`sessions`, `pair`, `memory`) and checks them so a typo fails at startup with a clear message.

## Chat client

A thin wrapper around `requests` for the OpenAI-compatible Chat Completions API. Sends messages and
optional tool schemas, parses tool calls, and tracks tokens, cost, and latency. Raises
`BudgetExceeded` when the token budget is used up and `ClientError` for anything that went wrong on
the wire.

## Pair mode

- **REPL** reads a line, dispatches slash commands, and prints replies.
- **File context** keeps the set of files added with `/add` and builds the context message.
- **Edit blocks** parses SEARCH/REPLACE blocks from the model's reply, shows a diff, applies the
  edits, and keeps a backup so `/undo` can restore it.
- **Git helpers** gets the diff for `/commit` and runs the commit.

## Agent mode

- **Agent loop** sends the conversation to the model, runs each tool call through approval and then
  the tool, appends results, and checks the six stop conditions after every step.
- **Tools** implements `read_file`, `write_file`, `run_command`, and `finish`, plus their JSON
  schemas. All paths are resolved inside the workspace root.
- **Approver** decides allow or deny for each tool call (ask, rules, or auto mode) and writes every
  decision to the JSONL log. The approval prompt shows the full call with control characters
  escaped.
- **Policy** is a hard deny list for paths and commands, checked by the approver before anything
  else in every mode. Nothing can override a policy deny. It also gives the approver the resolved,
  root-relative path that path rules are matched against.
- **Compaction** summarizes the older middle of the conversation when its estimated size goes over
  the limit, and falls back to blanking old tool outputs if the summary call fails.
- **Sessions** saves a run's messages and state as JSON under `.assistant/sessions/` after every
  step, lists them, and builds the conversation to continue from on `--resume`.

## Safe text

`assistant/safe_text.py` has the two helpers for text we didn't write: `escape_control` for
anything printed to the terminal, and `mark_untrusted` for tool output sent back to the model.

## Knowledge base

A folder of Markdown notes maintained by the model (`assistant/memory/kb.py`). `ingest` turns a
source file into notes, `query` answers from them, and `lint` checks links and the index without
calling the model. Page names and the model's JSON reply are checked before anything is written,
and `index.md` is always rebuilt by the code. When `memory.enabled` is on, the agent loop adds a
read-only `search_memory` tool that uses the same keyword search as `query`.

## Eval harness

Runs each task in `evals/tasks/` several times against a fresh copy of its fixture repo, records
pass/fail, cost, and latency, and writes a report. `gate.py` fails CI if the pass rate drops under
the threshold. `evals/injection/` holds the 10 prompt-injection cases and their runner.
