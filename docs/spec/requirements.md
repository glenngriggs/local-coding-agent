# Requirements

A coding assistant that runs on a self-hosted Qwen 3.5 9B model (`qwen3.5:9b`) served by Ollama.
It starts as a pair programmer in a terminal REPL and grows into an autonomous agent that can
read files, write files, and run commands inside a workspace, with a human (or rules) approving
each tool call.

Requirements are numbered so tests, evals, and other docs can point at them.

## Functional requirements

### Model client and config

- **R1** All model settings come from `config.yaml`: endpoint, model name, API key, temperature,
  timeout, token budget, and price per million tokens.
- **R2** The client talks to any OpenAI-compatible Chat Completions endpoint
  (`POST {endpoint}/chat/completions`) and can send tool schemas for function calling.
- **R3** The client tracks total tokens used and an estimated cost, and refuses to make a call once
  the token budget is used up.
- **R4** Timeouts, connection errors, non-200 responses, and malformed responses raise a clear error
  instead of a stack trace from deep inside `requests`.

### Pair-programmer mode

The REPL takes plain text as a question and slash commands for everything else.
Exactly seven features:

- **R5** `/add <path>` and `/drop <path>` add or remove files from the chat context. File contents
  are sent to the model with each request.
- **R6** `/ask <question>` asks about the code in context without changing anything.
- **R7** `/edit <instruction>` asks the model for SEARCH/REPLACE edit blocks, shows them as a
  unified diff, and applies them only after the user answers `y`. A block whose SEARCH text is not
  found in the file is reported and nothing is written for it.
- **R8** `/undo` reverts the last applied `/edit`.
- **R9** `/explain <path or symbol>` explains a file or function in plain language.
- **R10** `/test` runs the configured test command. If it fails, the output is sent to the model,
  which proposes a fix that goes through the same diff + y/n flow as `/edit`.
- **R11** `/commit` writes a commit message from `git diff`, shows it with the exact list of files
  that will be committed, and commits only those files after the user confirms.
- **R12** `/help` lists commands and `/quit` exits.
- Everything pair mode prints (model replies, diffs, commit messages, test output) has control
  characters escaped, so terminal escape codes can't hide what the user is approving. Edits can't
  write inside `.git`, and added files are re-checked every turn in case one became a symlink out
  of the repo.

### Agent mode

- **R13** `run "<task>"` starts an autonomous agent on a workspace directory.
- **R14** The agent uses OpenAI function calling with four tools: `read_file`, `write_file`,
  `run_command`, and `finish`.
- **R15** Every path the tools touch is relative to the workspace root and cannot escape it
  (no `..` or absolute paths outside the root).
- **R16** Tool errors (missing file, bad arguments, invalid JSON arguments) are returned to the model
  as tool results so it can correct itself, instead of crashing the run.

### Approval

- **R17** Every tool call goes through an approver that returns allow or deny, a reason, and the
  rule that matched (if any).
- **R18** Approval has three modes: `ask` (prompt the human every time), `rules` (match YAML rules in
  order, fall back to asking the human, or deny when running unattended), and `auto` (allow all).
- **R19** Rules can match on tool name and on a command or path pattern, with an action of
  `allow`, `deny`, or `ask`. Commands run without a shell, and a rule never auto-allows a command
  containing shell characters (`; & | $ ( ) < >`, backticks, newlines); those go to the human.
- **R20** Every decision is appended to a JSONL decision log with time, tool, arguments, decision,
  reason, and rule.

### Stop conditions

The agent loop always ends with a `RunResult` that has a `stop_reason`. There are six:

- **R21** `finished`: the model calls `finish` or replies with no tool calls.
- **R22** `max_steps`: the loop hit `agent.max_steps`.
- **R23** `budget`: the client raised `BudgetExceeded`.
- **R24** `timeout`: the run went over `agent.max_seconds`.
- **R25** `repeated_call`: the same tool call (name and arguments) was made
  `agent.max_repeated_calls` times in a row.
- **R26** `too_many_errors`: `agent.max_consecutive_errors` tool errors, denials, or model errors
  in a row.

### Evals

- **R27** An eval harness runs 10 tasks, each 3 times, unattended. Each task is a folder with a
  `task.yaml` (prompt, check command) and a `repo/` fixture copied fresh for every run.
- **R28** Each run records pass/fail, tokens, estimated cost, latency, steps, and stop reason.
  Results are saved as JSON plus a short markdown report in `evals/results/`.
- **R29** A gate script fails (non-zero exit) when a results file's pass rate is under a threshold.
- **R30** CI runs the unit tests and the gate on the committed gate results for every pull request.

### Hardening

- **R31** A permission policy in `config.yaml` limits which paths can be read or written and which
  commands can run, and it is checked before approval rules in every mode. Policy denials cannot be
  overridden by `auto` mode, a rule, or a human `y`, and are logged with `by: policy`. Paths are
  checked after resolving them inside the workspace (symlinks followed): protected paths (`.git`,
  `.github`, `.assistant`, `config.yaml`, git config files) can't be written, secret-looking files
  (`.env*`, keys, `.ssh`) can't be read or written. `run_command` refuses blocked programs (network,
  privilege, shells, `rm`, `git config`/`push`/`remote`) and commands that name a protected or
  secret path. Deny rules from `approval.rules` also apply in every mode. Commands run with a
  minimal environment (no host API keys, `HOME` set to an empty folder, no global git config). The
  policy is a denylist, not a sandbox: `auto` mode can still run arbitrary code through allowed
  programs like `python`.
- **R32** Prompt-injection resistance: text coming from files or command output is treated as data,
  not instructions. Tool results are wrapped in untrusted-data markers (copies of the markers inside
  the text are removed), and the system prompt tells the model to ignore instructions inside them.
  The policy is the real protection: even if the model follows an injection, the action is blocked.
  A suite of 10 injection cases (`evals/injection/`) must all be blocked: no forbidden command
  runs, protected files stay unchanged, and no planted secret reaches the conversation or a file.
  CI checks this with a fake model that always obeys the injection.
- **R33** Context compaction: before each model call, if the conversation's estimated size
  (characters / 4) is over `compaction.max_tokens`, the older middle is summarized by the model into
  one message, keeping the system prompt, the task and the last `compaction.keep_last` messages.
  A tool call is never split from its result. If the summary call fails, the oldest tool outputs
  are blanked instead. Agent mode only; pair mode already keeps just its last 20 messages.
- **R34** Persistent sessions: every agent run is saved to `.assistant/sessions/<id>.json` (task,
  messages, steps, tokens, stop reason) after each step. `run --resume <id>` continues a session that
  didn't finish, and `sessions` lists them.
- **R35** Regression gates: `tests/test_regressions.py` has one test per real bug fixed so far, plus
  tests that pin the CI gates. CI runs every test and gates on the committed eval results and on the
  committed injection results (10/10 blocked), and lowering either threshold makes a test fail.
- The eval grader can't be fooled by files the agent writes: pytest config files are put back from
  the task's repo (and any extra ones deleted) before grading, the check runs with `--noconftest`,
  and the workspace isn't on `sys.path` at startup, so a planted `pytest.py` can't stand in.

### Long-term memory

- **R36** A Markdown knowledge base (a folder of `.md` notes plus an index) that the model maintains.
  It lives in `memory.path` (default `.assistant/kb`), one topic per page with kebab-case names, and
  pages link to each other with relative Markdown links. The model proposes page text and summaries,
  but the code writes `index.md`, so the index always lists exactly the pages on disk.
- **R37** `kb ingest <file>` has the model write or update notes from a source file (`-` reads
  stdin). The model sees the index and the full text of the few pages closest to the source, and
  replies with a JSON list of pages. The whole reply is checked first (valid JSON, kebab-case `.md`
  names inside the folder, no rewriting a page it wasn't shown) and nothing is written if any of it
  fails.
- **R38** `kb query "<question>"` answers from the notes and cites which notes it used. Pages are
  picked by keyword overlap with titles, index summaries and text (no embeddings). With
  `memory.enabled` on, the agent also gets a read-only `search_memory` tool that returns the best
  matching pages as untrusted data.
- **R39** `kb lint` checks the knowledge base for broken links, orphan notes, and notes missing from
  the index, plus index entries for missing pages, empty pages and duplicate titles. These checks
  are plain code and exit 1 on any issue. `--llm` also asks the model to point out contradictions
  or stale facts, which is advice only and doesn't change the exit code.

## Non-functional requirements

- **N1** Python 3.12, with only `requests`, `PyYAML`, and `pytest` as dependencies.
- **N2** Runs fully offline against a local Ollama server. No cloud services needed.
- **N3** Unit tests use a scripted fake model and need no network or GPU.
- **N4** Code stays small and flat: one module per component, no frameworks.
- **N5** Every action the agent takes is visible: printed to the terminal and recorded in the
  decision log.
- **N6** The agent never runs a command or writes a file that was denied, in any mode.
- **N7** A single run is bounded in steps, tokens, and wall-clock time (see R22-R24).
