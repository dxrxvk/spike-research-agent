# B4 plan: stop norm() stripping the leading dot from paths in dot-leading folders

Written by the planner stage on 5 Dec 2026. Nothing was run; the table is derived by hand.

## Cause
- `src/bugloc/agent.py:48`: `norm` uses `lstrip("./")`, which strips every leading `.` and `/` character, not the prefix `./`. So `.github/scripts/release.py` becomes `github/scripts/release.py`.
- `agent.py:57-58`: `split_valid` checks that cleaned name with `resolve(...).is_file()`; it fails and the name is rejected.
- `agent.py:75-88`: a rejected first name triggers the second agent run. If that run gives the same name, `files == []`.

## Change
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

## Unit tests
All in `tests/test_bugloc.py`, using the existing fixtures; no model calls.
1. `test_norm_table`: parametrised over the 14 rows above, asserting each output exactly.
2. `test_dot_leading_folder_file_is_returned_in_one_run`: create `.github/scripts/release.py` in the repo fixture; one answer naming it and `pkg/a.py`; assert both are returned in order, `attempts == 1` and exactly one agent run. Then the same with a `./` prefix.
3. `test_split_valid_dot_names`: with that file and a `.env` file present, `split_valid(repo, [".github/scripts/release.py", ".env", "../outside.py", "/pkg/a.py"])` equals `([".github/scripts/release.py", "pkg/a.py"], [".env", "../outside.py"])`.
4. `test_model_paths_are_normalised` in `tests/test_factory.py` and the eight B3 tests stay unchanged and must still pass.

## Expected result
No target cases. The gate should show the same score within the band and no errors. The new rule differs from today's only when a name starts with a dot-leading segment or `..` once any `./` and `/` are removed.

## Risks
- A raw `../pkg/a.py` or `.pkg/a.py` that today cleans to a real file would now be rejected and cost a second ask.
- A real file in a dot-leading folder can now appear in `files`; that is the ticket's intent.

## Verified and assumed
Verified by reading: the baseline has 126 rows holding 223 cleaned names; none starts with `.` or `/` or contains a backtick, colon, backslash or space, so 0 of the 223 change under the new rule. No answer-key path starts with a dot. `norm` is called only at `agent.py:57` and in one test.

Assumed: the agent did not write a baseline name with a leading `..` or a stray leading dot. The baseline stores cleaned names, not what the agent wrote, so the zero count applies to the cleaned forms only.
