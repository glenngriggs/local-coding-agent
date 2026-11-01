# Eval results

Each file here is one full run of `python -m evals.run`: 10 tasks, 3 runs each,
graded by hidden tests. `baseline` is the agent before any eval work and
`latest` is the current agent. CI gates on `latest.json`.

| | Baseline | Latest |
|---|---|---|
| Pass rate | 23/30 (77%) | 23/30 (77%) |
| Stopped by too_many_errors | 7 | 0 |
| Stopped by repeated_call | 1 | 0 |
| Commands denied | 69 | 23 |
| Mean latency per run | 44.7s | 68.6s |
| Median latency per run | 38.1s | 50.6s |
| Total tokens | 606,535 | 1,021,378 |

## What changed

Most baseline failures came from denied commands. The model kept trying
`python -c`, `grep`, `rm` and `pytest` with extra arguments, and three denials in
a row ended the run. The agent now lists the allowed commands in its first
message and again in every denial, and the system prompt says to check things by
adding a test instead of running one-off scripts.

The model also tended to stop once the existing tests passed, even when the task
listed cases they didn't cover. The prompt now asks it to cover every rule,
example and edge case from the task and docstrings with a test before it calls
finish.

In one run the model kept sending the same file back until the repeated-call
limit stopped it, so `write_file` now says when a write changed nothing.

## Result

Every run now ends with the model calling finish, and parse_duration went from
1/3 to 2/3. The overall pass rate didn't move, because cart_discount_bug dropped
from 1/3 to 0/3. The runs that still fail are reasoning mistakes, not tool or
loop problems. On validate_signup the model uses `isalnum()`, which accepts
non-ASCII letters like "é". On cart_discount_bug it rounds the discount down
instead of the final price. Writing the extra tests makes runs slower and uses
more tokens.

I also tried turning Qwen's thinking mode back on for the two stuck tasks. It
passed 1 of 6 runs against 0 of 6, which isn't enough to justify the extra time,
so it stays off.
