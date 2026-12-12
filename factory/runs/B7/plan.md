# Plan for B7: reading past the end of a file returns nothing

Bug confirmed by tracing the code, not by running it: my planner rules limit Bash to reads, so I did not execute a script. The trace is unambiguous, and the builder's first failing test will be the live reproduction.

## Cause
`src/bugloc/tools.py:67-71`. For a 3-line file with `start=10`:
- line 68: `end = min(409, 409, 3)` gives 3
- line 69: `range(10, 4)` is empty, so `body` is `""`
- line 70: `end < len(lines)` is `3 < 3`, false, so `more` is `""`
- line 71: returns `""`, the same reply an empty file gives.

Nothing checks `start` against `len(lines)`.

## Change
One file, `src/bugloc/tools.py`, inside `read_file` only. Directly after `start = max(start, 1)` (line 67 today; B6 may shift it, so anchor on the statement), add:

    if start > len(lines) and start > 1:
        n = len(lines)
        return f"error: {path} has {n} line{'' if n == 1 else 's'}, so there is no line {start}"

Example: `error: app/models.py has 3 lines, so there is no line 10`. The `error: ` prefix matches the tool's other failure replies. No change to `grep`, `list_dir`, `resolve`, constants or the docstring (the docstring is part of the tool description the model sees).

## Unit tests
Add to `tests/test_harness.py`, using the existing `repo` fixture plus a 3-line file `app/three.py` written in the test. No model calls.
1. `test_read_past_end_says_how_many_lines`: `start=10` returns exactly `error: app/three.py has 3 lines, so there is no line 10`. Fails today (returns `""`).
2. Same test or a second: `start=4` (one past the end) returns the message; a 1-line file with `start=2` says `has 1 line,`. Both fail today.
3. `test_reads_inside_the_file_are_unchanged` (passes before and after, pins behaviour): default read returns `1: a\n2: b\n3: c`; `start=3` returns `3: c`; `start=2, end=2` returns `2: b\n... 1 more lines`; `start=0` and `start=-5` equal the default read; an empty file read with defaults returns `""`.

## Expected result
No target cases. Every read with `start <= len(lines)` takes the old path byte for byte, so the 42 gate cases see different text only where the agent already asked for a line past the end and got `""`. The baseline file holds no tool traces, so how often that happens is unknown; it should be rare, and the new reply is more useful than an empty one. Score should stay within the 0.03 band around 86 of 126.

## Edge cases needing a decision
- Empty file, default read (`start=1`): I recommend leaving it as `""`. Eval repos contain empty `__init__.py` files, and changing this would alter ordinary reads; the `start > 1` guard keeps it. Alternative: return `(empty)` like `list_dir`, which is a wider change than the ticket.
- Empty file, `start=10`: gets `error: x has 0 lines, so there is no line 10` under the plan.
- `end` smaller than `start` inside the file (e.g. `start=5, end=2` on 10 lines): today returns an empty body plus `... 8 more lines`, which is also misleading. Not in the ticket; I recommend leaving it and opening a candidate.
- `end=0`: treated as "no end" by `end or ...`. Left as is.
- `start` equal to the last line: returns that line, unchanged, pinned by test 3.
- `start` of 0 or below: clamped to 1, unchanged, pinned by test 3.

## Risks
- The new reply adds a few tokens and may prompt one extra read where the agent previously stopped on an empty reply; tool-call budget is the only thing that could feel it.
- B6 edits `grep` in the same file first: cut B7's branch after B6 settles to avoid a merge conflict; the two changes do not overlap.
