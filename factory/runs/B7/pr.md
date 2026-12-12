## Ticket B7: Reading past the end of a file returns nothing, with no error

In src/bugloc/tools.py, make read_file say how many lines the file has when start is beyond the last line. Reads inside the file are unchanged.

**Evidence:** Bug report. Call read_file on a 3-line file with start=10. Expected: a short message that the file has 3 lines. Actual: an empty string, which the agent cannot tell from an empty file.

**Targets:** none named

## Gate: PASS

Every bug case with repeats on the `anthropic` profile, compared case by case with the baseline. Scored by plain code.

| Measure | Baseline | New |
|---|---|---|
| Runs | 126 | 126 |
| Errored runs | 0 | 0 |
| Score (hit1) | 68% | 67% |
| Cases where every repeat answered and agreed | 39 of 42 | 38 of 42 |
| Mean time per run | 15s | 12s |
| Tokens | 3,623,657, about $0.36 at the input price | 3,371,547, about $0.34 at the input price |

Cases that changed:
- seaborn-2502: right -> wrong (2 of 3 to 1 of 3)

## Held-back cases (report only)

Cases no ticket has used. Nothing passes or fails on this table.

| Measure | Baseline | New |
|---|---|---|
| Runs | 48 | 48 |
| Errored runs | 0 | 0 |
| Score (hit1) | 46% | 50% |
| Cases where every repeat answered and agreed | 14 of 16 | 14 of 16 |
| Mean time per run | 16s | 12s |
| Tokens | 1,356,410, about $0.14 at the input price | 1,318,835, about $0.13 at the input price |

## Plan, as approved

One file, `src/bugloc/tools.py`, inside `read_file` only. Directly after `start = max(start, 1)` (line 67 today; B6 may shift it, so anchor on the statement), add:

    if start > len(lines) and start > 1:
        n = len(lines)
        return f"error: {path} has {n} line{'' if n == 1 else 's'}, so there is no line {start}"

Example: `error: app/models.py has 3 lines, so there is no line 10`. The `error: ` prefix matches the tool's other failure replies. No change to `grep`, `list_dir`, `resolve`, constants or the docstring (the docstring is part of the tool description the model sees).

## Review

By a reviewer agent that saw the ticket and the diff, not the plan.

APPROVE: the diff does what B7 asks, reads inside the file are unchanged, and nothing is out of scope.

None.

What I checked:
- **Ticket behaviour:** `src/bugloc/tools.py:68-70` returns `error: app/three.py has 3 lines, so there is no line 10` for the ticket's evidence case (3-line file, `start=10`). It also covers one past the end (`start=4`), the singular form ("1 line") and an empty file with `start>1` ("0 lines").
- **Reads inside the file:** no output changed. The new branch only fires when `start > len(lines)` and `start > 1`, which on the base always produced an empty string. `start=0` and negative starts still clamp to 1, and `end` handling and the "... N more lines" suffix are untouched.
- **Empty file, default read:** `start=1` still returns `""`, guarded by the `start > 1` clause. This is the legitimate "empty file" reply, and it is now distinguishable from a past-the-end read.
- **Callers:** nothing else in `src/` parses `read_file` output or the `error:` prefix, so no caller behaviour changes.
- **Tests:** with the change, all 13 tests in `tests/test_harness.py` pass. Against the base `src` (exported to a scratch copy, worktree untouched), `test_read_past_end_says_how_many_lines` and `test_read_one_past_end_and_singular_line_count` fail, and `test_reads_inside_the_file_are_unchanged` passes, as it should.
- **Scratch-run caveat:** two profile tests (`test_profile_comes_from_the_environment_then_models_yaml`, `test_every_profile_sets_the_locate_model`) also failed in the scratch copy. The diff does not touch them and they pass in the worktree; the likely cause is that my scratch copy did not include `models.yaml`, which I did not confirm.
- **Model calls:** the new tests use only `tmp_path` files and `make_tools`; none.
- **Protected files:** none touched. The diff is `src/bugloc/tools.py` and `tests/test_harness.py` only, in one commit (`ddc8fdf`).
- **Fitting to the test:** none. The fix is generic and the test fixtures (`app/three.py`, `app/one.py`, `app/empty.py`) are synthetic; nothing references `bugloc_evals/cases.json`. I did not open or search `bugloc_evals/heldout.json`.

## What merging does

- Adds the code change and its unit tests.
- Leaves the baseline as it is. This run scored 67% against 68%, inside the allowance, and the higher bar is kept.
- Adds the run record in `factory/runs/B7/` (plan, review, gate results, status).

Traces of the gate run are in LangSmith under the tag `ticket:B7`.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
