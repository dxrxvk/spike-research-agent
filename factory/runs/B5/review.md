# Review of B5

Written by the factory-reviewer agent on 7 Dec. It saw the ticket and the diff only.

Verdict: APPROVE

## Verdict
The diff does what B5 asks: a missing, unreadable or empty `--issue` file now ends with a one-line message and exit 1, matching the existing `--repo` check. It touches only `src/bugloc/cli.py` and a new `tests/test_cli.py`, with no protected paths and nothing aimed at an eval case.

What the reviewer ran:
- `uv run pytest -q` in the worktree: 59 passed.
- The new tests against a scratch copy of the `factory` base: 5 of 6 fail (FileNotFoundError, IsADirectoryError, UnicodeDecodeError, and two "DID NOT RAISE" for empty files); only the valid-file test passes. So the tests do reproduce the crash before the fix.
- The real CLI by hand: missing file, `chmod 000` file, directory, empty `/dev/stdin`, and bad `--repo` each print one line and exit 1.
- The tests make no model calls: `locate` is replaced with a fake, and each refusal test asserts the fake was never called.

## Findings
No blocking findings.

1. **Minor** — `tests/test_cli.py:54`: the "unreadable" branch is only unit-tested through `UnicodeDecodeError`, which is a `ValueError`, not an `OSError`. If `OSError` were dropped from the `except` at `src/bugloc/cli.py:27`, a `chmod 000` issue file would go back to a traceback and no test would fail. The branch does work today (checked by hand).
2. **Minor** — `src/bugloc/cli.py:21`: `Path.exists()` returns False on a permission error, so an issue file inside a directory the user cannot search is reported as "does not exist" rather than "cannot be read". It is still one line and a non-zero exit, so the ticket is met; only the wording is wrong.
3. **Minor** — `src/bugloc/cli.py:28`: the message includes `{e}`, and the `OSError` text already contains the path, so the path prints twice on a permission error. Still one line.
4. **Minor** — `src/bugloc/cli.py:29`: a whitespace-only file is treated as empty (`issue.strip()`). This is a reasonable reading of "empty" and is tested, but it is a behaviour change for callers: such a file used to be sent to the model and is now refused.

## Outside the ticket
- `src/bugloc/cli.py:23` adds an explicit "is a directory, not a file" refusal and line 27 catches `UnicodeDecodeError`. Neither is named in the ticket, but both fall under "unreadable" and would otherwise be tracebacks; not scope creep.
- Nothing else. The diff is 2 files (`src/bugloc/cli.py` +12/-1, `tests/test_cli.py` new), with no changes under protected paths and no reference to any eval case.
