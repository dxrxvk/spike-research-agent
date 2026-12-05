## Ticket B4: Stop norm() stripping the leading dot from paths in dot-leading folders

In src/bugloc/agent.py, norm() should remove a leading "./" prefix, not every leading dot and slash, so a path such as .github/scripts/release.py is kept as written.

**Evidence:** From the B3 review: norm() uses lstrip("./"), which turns a real file such as .github/scripts/release.py into github/scripts/release.py. Since B3 that name fails the file check, costs a second agent run, and the answer comes back empty.

**Targets:** none named

## Gate: PASS

Every bug case with repeats on the `anthropic` profile, compared case by case with the baseline. Scored by plain code.

| Measure | Baseline | New |
|---|---|---|
| Runs | 126 | 126 |
| Errored runs | 0 | 0 |
| Score (hit1) | 68% | 67% |
| Cases where every repeat answered and agreed | 39 of 42 | 40 of 42 |
| Mean time per run | 15s | 15s |
| Tokens | 3,623,657, about $0.36 at the input price | 3,529,674, about $0.35 at the input price |

Cases that changed:
- seaborn-2502: right -> wrong (2 of 3 to 0 of 3)

## Held-back cases (report only)

Cases no ticket has used. Nothing passes or fails on this table.

| Measure | Baseline | New |
|---|---|---|
| Runs | 48 | 48 |
| Errored runs | 0 | 0 |
| Score (hit1) | 46% | 48% |
| Cases where every repeat answered and agreed | 14 of 16 | 15 of 16 |
| Mean time per run | 16s | 15s |
| Tokens | 1,356,410, about $0.14 at the input price | 1,268,252, about $0.13 at the input price |

## Plan, as approved

Only `src/bugloc/agent.py`: add `import re` and replace `.lstrip("./")` in `norm` with removal of the regex prefix `^(?:\.?/)+`. The order is unchanged: `strip()`, strip backticks, prefix removal, `split(":")[0]`. The rule: drop any run of leading `./` and `/`; keep a dot that begins a name, and keep `..`.

| Input | Output | Differs from today |
|---|---|---|
| `./src/x.py` | `src/x.py` | no |
| `src/x.py` | `src/x.py` | no |
| `.github/scripts/release.py` | `.github/scripts/release.py` | yes (was `github/scripts/release.py`) |
| `./.github/a.py` | `.github/a.py` | yes (was `github/a.py`) |
| `../x.py` | `../x.py` | yes (was `x.py`); `resolve` now rejects it as outside the repo |
| `/abs/path.py` | `abs/path.py` | no |
| `.//src/x.py` | `src/x.py` | no |
| `././src/x.py` | `src/x.py` | no |
| a backticked `src/x.py` | `src/x.py` | no |
| `src/x.py:12` | `src/x.py` | no |
| `src/x.py:12-20` | `src/x.py` | no |
| `.env` | `.env` | yes (was `env`); `resolve` rejects it as a secrets file |
| empty string | empty string | no |
| `.\src\x.py` | `.\src\x.py` | yes (was `\src\x.py`); not a file on POSIX either way |

Leading `/` is still stripped, which the ticket text does not mention, so that `/src/x.py` cleans as it does today.

No change to `split_valid`, `locate`, `SYSTEM`, or the two `lstrip("./")` calls in `src/spike_agent/nodes/`.

## Review

By a reviewer agent that saw the ticket and the diff, not the plan.

APPROVE: the diff does what B4 asks, touches no protected path, and the new tests fail on the old code and pass on the new. Two low-severity behaviour changes are noted, neither a gate risk that can be built from realistic model output.

1. `src/bugloc/agent.py:32` (low): names starting with `..` or three or more dots are no longer cleaned to a real file. `../top.py` used to become `top.py`; it is now kept and rejected as outside the repo. An ellipsis-style prefix such as `.../pkg/a.py` used to become `pkg/a.py`; it now keeps its dots and is not a file. If such a name is first, it costs a second agent run; if second or third, it is dropped. Keeping `..` is arguably more correct, but the ticket only talks about dot-leading folders, so it is a change the ticket does not name. A gate risk only if a baseline run answered in one of these shapes, which is unlikely given the prompt asks for paths as `list_dir` shows them.
2. `src/bugloc/agent.py:53` with `:63-67` (low): a name that leaves the repo and comes back in, such as `../repo/pkg/a.py`, is now accepted as written and not made canonical, so it would miss the answer key with no second ask. The old code was wrong on this input too, differently. The same pass-through already existed for `github/../pkg/a.py`.

Old against new on 83 inputs: dot-leading folders and files are now kept (better); `.env` is rejected both ways; `..` and ellipsis prefixes are kept instead of stripped (finding 1); bare `.`, `..` and `...` are no longer emptied but are still rejected by the file check. Everything else is identical: plain relative paths, `./`, repeated `./`, leading `/`, backticks, line suffixes, whitespace, empty strings.

Regex edge cases behave as the code comment says. Only `split_valid` calls `norm`; the CLI and the runner see it through `Located.files`. No answer-key path is in a dot-leading folder.

Tests: 101 passed in the worktree. Against the old code, 7 of the new tests fail. Gaps, none blocking: no test for `.`, `..` or `./.` reaching the file check; none for `.../x.py` or the `../repo/pkg/a.py` shape.

## What merging does

- Adds the code change and its unit tests.
- Leaves the baseline as it is. This run scored 67% against 68%, inside the allowance, and the higher bar is kept.
- Adds the run record in `factory/runs/B4/` (plan, review, gate results, status).

Traces of the gate run are in LangSmith under the tag `ticket:B4`.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
