# Lifecycles

## Agent run

A run moves between thinking (waiting on the model) and handling tool calls until one of the six
stop conditions fires. Budget and timeout are checked around every model call, the rest after each
step.

```mermaid
stateDiagram-v2
    [*] --> Thinking: run(task)

    Thinking --> ToolCall: reply has tool calls
    Thinking --> Finished: reply has no tool calls
    Thinking --> Budget: BudgetExceeded
    Thinking --> Timeout: over max_seconds

    ToolCall --> Finished: finish tool
    ToolCall --> RepeatedCall: same call max_repeated_calls times
    ToolCall --> ToolError: bad arguments
    ToolCall --> Approval

    Approval --> Executing: allowed
    Approval --> Denied: denied

    Executing --> StepDone: tool result
    Executing --> ToolError: tool raised an error
    Denied --> StepDone
    ToolError --> StepDone

    StepDone --> TooManyErrors: max_consecutive_errors in a row
    StepDone --> MaxSteps: step count = max_steps
    StepDone --> Timeout: over max_seconds
    StepDone --> Thinking: keep going

    Finished --> [*]
    MaxSteps --> [*]
    Budget --> [*]
    Timeout --> [*]
    RepeatedCall --> [*]
    TooManyErrors --> [*]
```

| Stop state | `stop_reason` | Requirement |
| --- | --- | --- |
| Finished | `finished` | R21 |
| MaxSteps | `max_steps` | R22 |
| Budget | `budget` | R23 |
| Timeout | `timeout` | R24 |
| RepeatedCall | `repeated_call` | R25 |
| TooManyErrors | `too_many_errors` | R26 |

Denials, tool errors, and model errors (`ClientError`, retried on the next step) all count toward
`too_many_errors`. A successful tool call resets the counter. A call whose arguments are not valid
JSON, or are missing a field, skips approval and goes straight back to the model as an error, since
there is nothing to approve.

## Session

A session holds the messages of one agent run. It is saved after every step so a crash or a stop
condition doesn't lose work, and a session that didn't finish can be resumed later with a fresh
step budget. Steps and tokens add up across resumes.

```mermaid
stateDiagram-v2
    [*] --> New: run(task)
    New --> Active: first model call
    Active --> Active: step
    Active --> Compacted: near token limit
    Compacted --> Active: summary replaces old turns
    Active --> Saved: after each step / on stop
    Saved --> Active: next step
    Saved --> Resumed: run --resume <id>
    Resumed --> Active
    Saved --> [*]
```
