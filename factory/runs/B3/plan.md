# B3 plan: reject an answer that is not a path in the repo and ask again

Written by the planner stage on 5 Dec 2026. Nothing was run.

## Cause
- `src/bugloc/agent.py:45` returns `[norm(f) for f in res.files][:3]` with no check against the repo, so whatever string the model writes becomes `files[0]`.
- `norm()` (`agent.py:36-38`) only strips whitespace, backticks, leading `./` and a `:line` suffix; it cannot tell a path from junk.
- `with_retry` (`src/spike_agent/agents.py:31-41`) retries only on an exception, and a junk answer is a schema-valid `Localisation`, so it passes with `attempts: 1`.
- Evidence rows: click-2703 #1 `["$key"]`, pydantic-13631 #2 `["True", "False"]` (both right on the other two repeats); v1 lark-1382 #3 `["'"]`; screening click-3019 (a prose fragment) and click-2703 `$key"`.

## Change
Only `src/bugloc/agent.py`. No change to `SYSTEM`, `Localisation`, `Located`, `norm`, `cli.py` or `agents.py`.

1. Add `split_valid(repo_path, names) -> tuple[list[str], list[str]]`, returning (valid normed paths in order, rejected names as the model wrote them). A name is valid when `p = norm(name)` is non-empty and `resolve(Path(repo_path).resolve(), p).is_file()` is true (`resolve` from `spike_agent.tools`). Wrap in `except (ValueError, OSError)` and treat as invalid; `PathEscape` is a `ValueError`. Directories and escapes are therefore invalid.
2. In `locate`, after the existing `with_retry` call, compute `valid, rejected = split_valid(repo_path, res.files)`.
3. Trigger a second ask only when `res.files` is non-empty and its first name is not valid. A valid first name with invalid later names just drops the invalid ones, with no second run.
4. The second ask is one fresh `run_read_agent` call with the same `NODE`, `SYSTEM`, schema and `MAX_TOOL_CALLS`. The task is `f"Bug report: {issue}"` plus a module-level note:
   "\n\nYour previous answer named these as files, but they are not files in this repo: {names}. Search again with the tools and answer with paths relative to the repo root exactly as list_dir shows them."
   where `names = ", ".join(repr(n[:80]) for n in rejected)`.
5. Put the second call in `try/except Exception`. On failure, print one line to stderr and keep the first answer; never raise.
6. Choosing the result: if the second answer has any valid file, use its valid files with its `function` and `reasoning`. Otherwise use the first answer's valid files (possibly `[]`) with the first answer's `function` and `reasoning`. Apply `[:3]` after filtering.
7. Reporting when a second ask happens: `tokens` and `seconds` are the sum of both runs (first run only if the second raised), and `attempts` is the first call's attempts plus 1.
8. Update the module docstring's "one retry" line to mention the check.

## Unit tests
New file `tests/test_bugloc.py`, no model calls. A fixture builds `tmp_path/repo` with `pkg/a.py`, `pkg/b.py` and a directory `pkg/sub/`, plus `tmp_path/outside.py`. Each test monkeypatches `bugloc.agent.run_read_agent` with a fake that pops `(Localisation, tokens, seconds)` from a list and records its `task` argument.
- Junk then valid: `["$key"]` (100 tokens, 1.0s) then `["pkg/a.py"]` with function `f2` (200 tokens, 2.0s). Expect `files == ["pkg/a.py"]`, `function == "f2"`, 2 calls, `tokens == 300`, `seconds == 3.0`, `attempts == 2`. The second task contains the bug report and `'$key'`; the first task does not contain the note.
- Junk then junk: `["True", "False"]` then `["'"]`. No raise, `files == []`, function from the first answer, exactly 2 calls, `attempts == 2`.
- Valid first time: `["pkg/a.py", "pkg/b.py"]`. Exactly 1 call, files unchanged, `attempts == 1`, tokens and seconds passed through. Also a backticked `./pkg/a.py:10` gives `["pkg/a.py"]` in 1 call.
- Mix, first valid: `["pkg/a.py", "$key", "pkg/sub"]` gives `["pkg/a.py"]` in 1 call.
- Mix, first invalid: `["$key", "pkg/b.py"]` then junk gives `["pkg/b.py"]` in 2 calls, and the second task names `'$key'` but not `pkg/b.py`.
- Escape: `["pkg/../../outside.py"]` (a real file outside the repo) is rejected and triggers the second ask. `split_valid` on that name, `""`, `"pkg"` and a 5,000-character prose string returns no valid names and does not raise.
- Second ask raises: first `["$key", "pkg/b.py"]`, then the fake raises `ValueError`. Expect no raise, `files == ["pkg/b.py"]`, tokens from the first run only, `attempts == 2`.
- Cap: four valid files with the first valid return three, in 1 call.

## Expected result
- No named targets. Junk runs get a second run, and the other repeats suggest that run usually names the right file.
- An answer whose names are all files in the repo takes the same path as today: one run, same `files`, `function`, `tokens` and `attempts`. So no solid case can turn wrong from this change.
- Dropping a non-file cannot lose a hit, because the answer key holds files in the checkout.
- The second ask cannot add an error, because its failure is caught.

## Risks
- A junk-then-junk run now returns `[]` or a later-ranked valid file instead of the junk name; that is wrong either way under `hit1`, so the score is unaffected.
- About one extra run of roughly 30,000 tokens per 60 to 70 runs. On a case-insensitive disk a wrong-case path passes the check, which is the same outcome as today.

## Verified and assumed
Verified by reading: the cause lines; that `agents.py` has no way to continue a conversation; that `resolve` needs a resolved repo root; that the runner scores `files[0]` and catches exceptions as error rows; that the baseline has 126 rows, none with `attempts: 2`, and three rows whose names do not look like paths.

Assumed: every file named in a currently right baseline row exists in its checkout (the builder should confirm with a one-off script, no model calls, not committed); a fresh second run recovers a garbled answer.

Open point for the approver: an empty `files` list (pytest-1139 #3 in the baseline) does not trigger a second ask, because the ticket says "if the first name is not a file". Asking again on empty too would widen the ticket.
