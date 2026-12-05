# B2 plan: search past the first plausible file

Written by the planner stage on 5 Dec 2026. Read-only: nothing was run and no model was called. The planner did not open the held-back cases.

## Targets
Chosen: `pylint-3602` only. The planner's confidence that it turns right on 2 of 3 repeats is moderate at best, roughly a coin flip, untested. The other four candidates are rejected. If one moderate target is not enough to justify a gate, the honest alternative is to close B2 rather than add a second target.

Across three earlier gate files (9 runs per case) the gold file was never ranked first on any of the five. One correction to the ticket's evidence: `pytest-6997` repeat 3 in the current baseline listed the gold file third.

| Case | Where the agent went | Gold as home of the fix | Budget (inferred from tokens) | Step that reaches gold | Verdict |
|---|---|---|---|---|---|
| pylint-3602 | `pylint/pyreverse/diadefslib.py`, `extract_classes`, the traceback's repeated frame | `extract_classes` has a stop check at `diadefslib.py:176`, `self.classdiagram.has_node(klass_node)`, defined in `pylint/pyreverse/diagrams.py:208-210`. The recursion can only run away if that check says "not seen". Fairly clear-cut | 18-24k tokens: stopped early | Read the definition of the call the recursing function relies on to stop. One hop | Chosen |
| pytest-6997 | `src/_pytest/skipping.py` | Judgement call: `skipping.py:288-302` marks the teardown report as xfailed; `terminal.py` only counts reports | 11-21k: stopped early | None principled; B1's failure shape again | Rejected |
| pytest-14635 | `src/_pytest/fixtures.py`, steered by the report's long diagnosis | A fix in fixtures.py is equally defensible, and the path to `main.py` is several hops | 36-107k: near the limit | A multi-step chain across distant modules | Rejected |
| pylint-1234 | `pylint/checkers/typecheck.py`, which emits the message quoted in the report | Not derivable from the report: gold emits a different message, and no call chain links the two | 16-26k: stopped early | None | Rejected |
| click-2856 | `src/click/core.py`, `formatting.py`, both named in the report | Not derivable: the cited attribute is already annotated at this commit | 29-75k: mixed | None | Rejected |

## Cause
- `src/bugloc/agent.py:20-22`: `SYSTEM` says "Search the repo with the tools, then answer". Nothing asks the agent to test its first candidate.
- `src/bugloc/agent.py:30-33`: the schema has no place to record such a test.
- `MAX_TOOL_CALLS = 10` is not the constraint on the chosen target. The agent is never told its budget.
- B1 changed ranking only. Its agent ranked what it had read, and it had not read the other file. This ticket changes what gets read.

## Change
`src/bugloc/agent.py` only. `MAX_TOOL_CALLS` stays at 10.

1. Replace `SYSTEM` with exactly:

```
You locate the source file that must change to fix a reported bug. You can only read code.
Search the repo with the tools, then answer. List up to three files, most likely first, as paths
relative to the repo root exactly as list_dir shows them. Name source files, not tests or docs.

You have 10 tool calls. Keep two of them for this check, which you do once, before you answer.
Take the function in your first candidate where the fault shows. Find the condition or value in it
that should have prevented the fault: the check that should have stopped it, or the value that came
out wrong. If that condition or value comes from a call to a function, method or attribute defined
in a different file, find that definition with grep and read it. Read the definition itself, not
only the line that calls it.
Then decide. If the definition gives the wrong result for the input the report describes, its file
goes first and your first candidate second. If the definition is right and the calling function
uses it wrongly or passes it wrong input, keep your first candidate first and list the other file
second. If the function depends on nothing defined in another file, keep your answer and do not
search further.
```

2. In `Localisation`, add one required field between `reasoning` and `files`:

```python
check: str = Field(description="The check of your first candidate: the condition or value that should have prevented the fault, the path:line of its definition in another file as you read it, and which of the two is wrong. Write 'none' and why if the function depends on nothing defined in another file")
```

`check` is not copied into `Located`.

## Unit tests
In `tests/test_bugloc.py`, no model calls: update the `answer()` helper to pass `check="none"`; assert the field order; a `Localisation` without `check` raises; `SYSTEM` states the tool-call budget from `MAX_TOOL_CALLS` and contains "defined in a different file"; `MAX_TOOL_CALLS == 10`; `Located` has no `check` attribute.

## Expected result
- `pylint-3602` turns right only if the agent reads the definition and then judges it, not its caller, to be wrong. That last step is the uncertain one.
- The 27 solid cases: the default is "keep your first candidate first", and the check ends at once when nothing crosses a file boundary.
- Cost, on stated assumptions: 4.6 to 5.6 million tokens a gate, about $0.46 to $0.56; at worst about $0.68.

## Risks
- Solid cases where the fix is in a caller and a helper sits second (`click-3360`, `click-3019`, `click-2790`, `flask-5916`) could flip if the agent over-applies the rule.
- Runs that use 8 to 10 calls today may hit the limit during the check and pay for refused turns.

## Verified and assumed
Verified by reading: the ticket, the protected list, `agent.py`, `agents.py`, `tools.py`, the pass rule, all 126 baseline rows, the five candidates' rows in earlier gate files, the five issue texts, the cited code in each checkout, B1's plan and review, the existing tests.

Assumed, untested: that Haiku 5.5 does the check and reads the definition; that it judges the definition wrong on the target; that the gold fix for `pylint-3602` is in or near `has_node`; the per-run token increase.

## Amendment after review (approved by the user on 5 Dec 2026)

The reviewer asked for changes before the gate ran: the two reorder rules overlapped, and three situations had no rule while the `check` field stayed required. The user approved two wording fixes. Everything else in the plan stands.

The second paragraph of `SYSTEM` becomes exactly:

```
You have 10 tool calls. Keep two of them for this check, which you do once, before you answer.
Take the function in your first candidate where the fault shows. Find the condition or value in it
that should have prevented the fault: the check that should have stopped it, or the value that came
out wrong. If that condition or value comes from a call to a function, method or attribute defined
in a different file, find that definition with grep and read it. Read the definition itself, not
only the line that calls it.
Then decide. Move the definition's file first, and your first candidate second, only if changing
the definition alone would fix the report. If the definition is right and the calling function
uses it wrongly or passes it wrong input, or if a guard in the calling function would be the fix,
keep your first candidate first and list the other file second. If you are unsure, keep your order.
Do not do the check, and keep your order, in three cases: you have no tool calls left; the
definition is not in this repo; or the report does not describe a fault. If the function depends on
nothing defined in another file, keep your answer and do not search further.
```

The `check` field description becomes exactly:

```
The check of your first candidate: the condition or value that should have prevented the fault, the path:line of its definition in another file as you read it, and whether changing that definition alone would fix the report. Write 'none' and why if the function depends on nothing defined in another file. Write 'not done' and why if you had no tool calls left, the definition is not in this repo, or the report does not describe a fault
```

Tests: the phrase checks follow the new wording; the pin on `MAX_TOOL_CALLS == 10` is dropped, since the prompt already takes its number from the constant; one test is added that `locate()` passes `SYSTEM` and `MAX_TOOL_CALLS` to the harness.
