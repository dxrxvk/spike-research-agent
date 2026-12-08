## Ticket B5: bugloc run crashes with a traceback when the issue file is missing

In src/bugloc/cli.py, check the --issue file before reading it. A missing, unreadable or empty issue file should end with a one-line message and a non-zero exit, the way a bad --repo path already does.

**Evidence:** Bug report. Run `bugloc run --repo . --issue nope.txt`. Expected: a short message that the issue file was not found. Actual: a Python traceback ending in FileNotFoundError, because the file is read with no check. The --repo path is checked two lines earlier.

**Targets:** none named

## Gate: PASS

Every bug case with repeats on the `anthropic` profile, compared case by case with the baseline. Scored by plain code.

| Measure | Baseline | New |
|---|---|---|
| Runs | 126 | 126 |
| Errored runs | 0 | 0 |
| Score (hit1) | 68% | 70% |
| Cases where every repeat answered and agreed | 39 of 42 | 40 of 42 |
| Mean time per run | 15s | 10s |
| Tokens | 3,623,657, about $0.36 at the input price | 3,634,358, about $0.36 at the input price |

Cases that changed:
- pytest-1139: wrong -> right (1 of 3 to 2 of 3)

**Earlier gate runs, added by hand at the user's request.** The table above is the retry. The first gate run on 7 Dec failed: the score matched the baseline, but `click-3019` went from 3 of 3 to 1 of 3. This ticket changes only `src/bugloc/cli.py`, which the evals never load. The traces show an existing fault: the agent's answer is cut off when its reasoning quotes code containing a double quote (logged as candidate B8). A first retry was cut off by a network drop at 88 of 126 runs with no verdict. All three results files are in `factory/runs/B5/`.

## Held-back cases (report only)

Cases no ticket has used. Nothing passes or fails on this table.

| Measure | Baseline | New |
|---|---|---|
| Runs | 48 | 48 |
| Errored runs | 0 | 0 |
| Score (hit1) | 46% | 54% |
| Cases where every repeat answered and agreed | 14 of 16 | 13 of 16 |
| Mean time per run | 16s | 10s |
| Tokens | 1,356,410, about $0.14 at the input price | 1,372,787, about $0.14 at the input price |

## Plan, as approved

Only `src/bugloc/cli.py`, between the repo check (line 19) and the `from .agent import locate` line:
- If `not a.issue.exists()`: `raise SystemExit(f"{a.issue} does not exist")`.
- If `a.issue.is_dir()`: `raise SystemExit(f"{a.issue} is a directory, not a file")`.
- Read the text inside `try`; on `(OSError, UnicodeDecodeError)`: `raise SystemExit(f"{a.issue} cannot be read: {e}")`.
- If `not issue.strip()`: `raise SystemExit(f"{a.issue} is empty")`.
- Line 23 passes the already-read `issue` to `locate`.

Out of scope: `agent.py`, `tools.py` (B6, B7), changing `main()`'s signature, other argument validation, output format, and anything in `factory/protected.txt`.

## Review

By a reviewer agent that saw the ticket and the diff, not the plan.

The diff does what B5 asks: a missing, unreadable or empty `--issue` file now ends with a one-line message and exit 1, matching the existing `--repo` check. It touches only `src/bugloc/cli.py` and a new `tests/test_cli.py`, with no protected paths and nothing aimed at an eval case.

What the reviewer ran:
- `uv run pytest -q` in the worktree: 59 passed.
- The new tests against a scratch copy of the `factory` base: 5 of 6 fail (FileNotFoundError, IsADirectoryError, UnicodeDecodeError, and two "DID NOT RAISE" for empty files); only the valid-file test passes. So the tests do reproduce the crash before the fix.
- The real CLI by hand: missing file, `chmod 000` file, directory, empty `/dev/stdin`, and bad `--repo` each print one line and exit 1.
- The tests make no model calls: `locate` is replaced with a fake, and each refusal test asserts the fake was never called.

No blocking findings.

1. **Minor** — `tests/test_cli.py:54`: the "unreadable" branch is only unit-tested through `UnicodeDecodeError`, which is a `ValueError`, not an `OSError`. If `OSError` were dropped from the `except` at `src/bugloc/cli.py:27`, a `chmod 000` issue file would go back to a traceback and no test would fail. The branch does work today (checked by hand).
2. **Minor** — `src/bugloc/cli.py:21`: `Path.exists()` returns False on a permission error, so an issue file inside a directory the user cannot search is reported as "does not exist" rather than "cannot be read". It is still one line and a non-zero exit, so the ticket is met; only the wording is wrong.
3. **Minor** — `src/bugloc/cli.py:28`: the message includes `{e}`, and the `OSError` text already contains the path, so the path prints twice on a permission error. Still one line.
4. **Minor** — `src/bugloc/cli.py:29`: a whitespace-only file is treated as empty (`issue.strip()`). This is a reasonable reading of "empty" and is tested, but it is a behaviour change for callers: such a file used to be sent to the model and is now refused.

## What merging does

- Adds the code change and its unit tests.
- Leaves the baseline at 86 of 126. This run scored 88, but the change cannot reach the evals, so the gain is chance.
- Adds the run record in `factory/runs/B5/` (plan, review, gate results, status).

Traces of the gate run are in LangSmith under the tag `ticket:B5`.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
