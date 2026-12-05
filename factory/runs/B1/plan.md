# B1 plan: rank the file that holds the fault above the file where the symptom shows

Written by the planner stage on 5 Dec 2026. Nothing was run.

## Cause
- `src/bugloc/agent.py:15-17`: the system prompt only says "most likely first". Nothing tells the agent to separate the file where the fault is made from the file where it shows, so it leads with the module the report's wording matches.
- `src/bugloc/agent.py:20-23`: the schema goes `reasoning` then `files`. With `ProviderStrategy` (`src/spike_agent/agents.py:53-55`) the fields are written in order, so the ranking is written with no decision step before it.
- The three targets share one shape (read in the checkouts under `.spike/eval-repos/`):
  - sphinx-9686: `sphinx/ext/mathjax.py:86` only asks `domain.has_equations(pagename)` and acts on the answer. The wrong answer is computed in `sphinx/domains/math.py:72-77,136-140`.
  - pytest-14683: `src/_pytest/doctest.py:266-269,289-293` only calls `fm.getfixtureinfo(...)` and fills what comes back. The set of autouse fixtures is computed in `src/_pytest/fixtures.py:1752-1786,1843-1852`.
  - rich-2740: `rich/live.py:219-236` prints into a widget through `console.print`. The decision to emit to the notebook is in `rich/console.py:1998-2004`.
- General rule that ranks them right: follow the wrong value or action to the place it is first made wrong. A file that calls another and uses what comes back is not the origin.

## Change
`src/bugloc/agent.py` only.

1. Replace `SYSTEM` with exactly:

```
You locate the source file that must change to fix a reported bug. You can only read code.
Search the repo with the tools, then answer. List up to three files, most likely first, as paths
relative to the repo root exactly as list_dir shows them. Name source files, not tests or docs.

Before you answer, decide for each candidate file whether it produces the faulty behaviour or only
passes it along. A file produces it when its own code computes the wrong value or takes the wrong
decision. A file passes it along when it calls into another file and uses what comes back, or when
it is only where the report's wording points. Rank first the file that produces it. If a file is
given correct input and returns a wrong result, that file comes first. If a file hands wrong input
to code that then behaves as written, the file doing the handing comes first. Move a called file
above its caller only when you have read the line in it that is wrong; otherwise keep the caller first.
```

2. In `Localisation`, add one field between `reasoning` and `files` (order matters):

```python
origin: str = Field(description="One line per candidate file: 'produces' or 'passes along', and the path:line that shows it. Decide this before ranking")
```

3. Change the `files` description to: "Up to three repo-relative paths, the file that produces the faulty behaviour first".

Leave `function`, `Located`, `norm`, `locate`, `MAX_TOOL_CALLS` and the tools untouched. `origin` is not copied into `Located`, so the eval row and CLI output stay the same.

## Unit tests
New file `tests/test_bugloc.py`, no model calls:
- `list(Localisation.model_fields) == ["reasoning", "origin", "files", "function"]`.
- `SYSTEM` contains "produces the faulty behaviour" and "passes it along", and still contains "Name source files, not tests or docs".
- Monkeypatch `bugloc.agent.run_read_agent` to return a `Localisation` with two files; assert `locate()` returns them in the same order, normalised, with `function` and `reasoning` passed through and no `origin` attribute on `Located`.
- A `Localisation` without `origin` raises a validation error.

## Expected result
- The three targets turn right: in each, the agent already finds both files on all three repeats and has the origin in second place.
- Other cases should hold because the rule is two-way and defaults to the caller. 20 of the 29 right cases return the same first file with one file or an unrelated second file, so the rule has little to reorder.

## Risks
- Most at risk: right cases where the fix is in the caller and a helper it calls sits second. `seaborn-2502` and `click-2606` are both on 2 of 3 in the baseline, so one more lost repeat fails the gate. `click-3360`, `click-3019`, `click-2790` and `flask-5916` have the same shape but sit on 3 of 3.
- Six right cases are on 2 of 3 in the baseline (`click-2606`, `click-2703`, `pydantic-13631`, `pylint-8567`, `seaborn-2502`, `seaborn-2907`). Any prompt change re-rolls all of them.

## Verified and assumed
Verified by reading: the ticket, the protected list, `agent.py`, `agents.py`, the pass rule, all 126 baseline rows, the three target issues and the cited code, and that the runner reads only `files`, `function`, `tokens` and `attempts`.

Assumed, untested: that Haiku 5.5 follows the rule and reorders; that the rich fix sits in `_check_buffer`; that the at-risk callers stay first; that `ProviderStrategy` emits fields in schema order.

The planner did not open the held-back cases or their baseline.
