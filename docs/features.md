# Pair mode features

Start it with `python -m assistant chat` (add `--root path/to/repo` to work on another repo).
Plain text is treated as a question. Everything else is a slash command.

1. **`/add` and `/drop`** pick which files the model can see. Files are read again on every turn,
   so the model always gets what's on disk, and paths outside the repo are refused.
   Tests: `tests/test_pair_context.py`

2. **`/ask`** asks about the code without changing anything. It sends the system prompt, the added
   files, and the last 20 messages of the chat. Tests: `tests/test_pair_ask.py`

3. **`/edit`** asks the model for SEARCH/REPLACE blocks, shows them as a diff, and writes the files
   only after you answer `y`. If a block doesn't match the file, the model gets the error and one
   more try. Tests: `tests/test_pair_edits.py`

4. **`/undo`** puts back the files from the last applied edit, and deletes any file that edit
   created. You can undo several edits in a row. Tests: `tests/test_pair_undo.py`

5. **`/explain`** explains a file, or one function or class with `path.py:name`. For Python files
   only that function or class is sent. Tests: `tests/test_pair_explain.py`

6. **`/test`** runs `pair.test_command` from `config.yaml` (or the command you pass). If it fails,
   the end of the output goes to the model and its fix goes through the same diff and `y/n` as
   `/edit`. Tests: `tests/test_pair_test.py`

7. **`/commit`** writes a one-line commit message from `git diff`, lists the exact files that will
   go in, and commits after you answer `y`. It uses the staged changes if there are any, otherwise
   it stages only the files it listed.
   Tests: `tests/test_pair_commit.py`

`/help` lists the commands and `/quit` leaves. The REPL itself is covered by
`tests/test_pair_repl.py`.
