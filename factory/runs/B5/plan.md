# Plan for B5: bugloc run crashes with a traceback when the issue file is missing

Written by the factory-planner agent on 7 Dec. B5 reproduces.

## Cause
`src/bugloc/cli.py:18-19` checks `--repo`, but `cli.py:23` calls `a.issue.read_text()` with no check.

`uv run --no-sync bugloc run --repo . --issue nope.txt` gave a 16-line traceback, exit 1, ending:
```
  File ".../src/bugloc/cli.py", line 23, in main
    found = locate(str(a.repo.resolve()), a.issue.read_text())
FileNotFoundError: [Errno 2] No such file or directory: 'nope.txt'
```
- **Unreadable:** `--issue src` (a directory) gave the same traceback shape, ending `IsADirectoryError: [Errno 21] Is a directory: 'src'`.
- **Bad repo, for comparison:** `--repo nope_dir` prints `nope_dir is not a directory`, exit 1.
- **Empty file:** not run, because it would make a model call. From the code, the empty string goes straight to `locate`.

## Change
Only `src/bugloc/cli.py`, between the repo check (line 19) and the `from .agent import locate` line:
- If `not a.issue.exists()`: `raise SystemExit(f"{a.issue} does not exist")`.
- If `a.issue.is_dir()`: `raise SystemExit(f"{a.issue} is a directory, not a file")`.
- Read the text inside `try`; on `(OSError, UnicodeDecodeError)`: `raise SystemExit(f"{a.issue} cannot be read: {e}")`.
- If `not issue.strip()`: `raise SystemExit(f"{a.issue} is empty")`.
- Line 23 passes the already-read `issue` to `locate`.

Out of scope: `agent.py`, `tools.py` (B6, B7), changing `main()`'s signature, other argument validation, output format, and anything in `factory/protected.txt`.

## Unit tests
New file `tests/test_cli.py`. Each test sets `sys.argv` with `monkeypatch` and replaces `bugloc.agent.locate` with a fake that records calls, so no model is reached. Use `tmp_path` as the repo.

1. Missing issue file: `pytest.raises(SystemExit)`, the code is a one-line string naming the path, fake not called. Fails today with `FileNotFoundError`.
2. Issue path is a directory: same assertions. Fails today with `IsADirectoryError`.
3. Non-UTF-8 bytes (`b"\xff\xfe\xff"`): same assertions. Fails today with `UnicodeDecodeError`.
4. Empty file, and whitespace-only file: same assertions. Fails today because no `SystemExit` is raised and the fake is called.
5. Valid file: the fake returns a stub with `files`, `function`, `reasoning`, `tokens`, `seconds`; assert return 0 and that the fake received the file's text. Passes before and after.

Avoid a `chmod 000` test, which passes wrongly when run as root.

## Expected result
No target cases. Tests 1-4 turn from failing to passing. No eval case can change: `bugloc_evals/run.py` calls `locate` directly and nothing in the eval path imports `bugloc.cli`, so the gate should match the baseline (86 of 126) within run-to-run noise.

## Risks
- **Whitespace-only counts as empty.** This is the planner's reading of "empty" in the ticket; drop `.strip()` if only zero-byte files should be refused.

## Amendment after the user read the plan (7 Dec)
- Whitespace-only counts as empty: kept.
- Piped input keeps working. The plan as first written refused anything that is not a regular
  file, which would reject `--issue /dev/stdin`. The check is now "does not exist" and "is a
  directory" only, so a pipe is still read, and the empty check still applies to what it yields.
- Tests 1 and 2 assert the new messages. No test for a pipe is required.
