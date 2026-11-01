# Sequences

## Pair mode: `/edit`

The user asks for a change. The model answers with SEARCH/REPLACE blocks, the user sees a diff, and
nothing is written until they say yes.

```mermaid
sequenceDiagram
    actor User
    participant REPL as REPL (repl.py)
    participant Ctx as File context (context.py)
    participant Client as Chat client (client.py)
    participant Model as Ollama (qwen3.5:9b)
    participant Edits as Edit blocks (edits.py)
    participant FS as Workspace files

    User->>REPL: /edit rename foo to bar
    REPL->>Ctx: build context message
    Ctx->>FS: read added files
    FS-->>Ctx: file contents
    Ctx-->>REPL: context message
    REPL->>Client: chat(system + context + instruction)
    Client->>Model: POST /chat/completions
    Model-->>Client: reply with SEARCH/REPLACE blocks
    Client-->>REPL: ChatResult
    REPL->>Edits: parse blocks
    alt a SEARCH block is not found
        Edits-->>REPL: error for that block
        REPL-->>User: show which block failed
    else all blocks match
        Edits-->>REPL: proposed edits
        REPL-->>User: unified diff, "Apply? [y/n]"
        User->>REPL: y
        REPL->>Edits: apply (keep backup for /undo)
        Edits->>FS: write files
        REPL-->>User: applied N edits
    end
```

## Agent mode: one step with a tool call

One pass through the loop where the model asks to run a command. The policy is checked first, then
the approver, and the decision is logged either way. Output from `read_file` and `run_command` goes
back to the model wrapped in untrusted-data markers.

```mermaid
sequenceDiagram
    participant Loop as Agent loop (loop.py)
    participant Client as Chat client (client.py)
    participant Model as Ollama (qwen3.5:9b)
    participant Approver as Approver (approval.py)
    participant Policy as Policy (policy.py)
    participant Log as Decision log
    actor Human
    participant Tools as Tools (tools.py)

    Loop->>Client: chat(messages, tools)
    Client->>Model: POST /chat/completions
    Model-->>Client: tool_call run_command("pytest -q")
    Client-->>Loop: ChatResult with tool_calls
    Loop->>Loop: check repeated call
    Loop->>Approver: decide(call)
    Approver->>Policy: check(call)
    alt policy denies
        Policy-->>Approver: deny
    else policy allows
        Policy-->>Approver: ok
        Approver->>Approver: match rules in order
        opt no rule matched and a human is present
            Approver->>Human: Allow run_command "pytest -q"? [y/n]
            Human-->>Approver: y
        end
    end
    Approver->>Log: append decision
    Approver-->>Loop: Decision(allow, reason, rule)
    alt allowed
        Loop->>Tools: run_command("pytest -q")
        Tools-->>Loop: exit code + output
        Loop->>Loop: wrap output as untrusted data
    else denied
        Loop->>Loop: tool result = "denied: reason"
    end
    Loop->>Loop: append tool result, check stop conditions
```
