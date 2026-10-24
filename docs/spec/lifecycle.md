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

Denials and tool errors both count toward `too_many_errors`. A successful tool call resets the
counter.

## Session

A session holds the messages of one agent run. It is saved after every step so a crash or a stop
condition doesn't lose work, and it can be resumed later with more steps or a follow-up task.

```mermaid
stateDiagram-v2
    [*] --> New: run(task)
    New --> Active: first model call
    Active --> Active: step
    Active --> Compacted: near token limit
    Compacted --> Active: summary replaces old turns
    Active --> Saved: after each step / on stop
    Saved --> Active: next step
    Saved --> Resumed: sessions resume <id>
    Resumed --> Active
    Saved --> [*]
```
