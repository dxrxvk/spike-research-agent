## Ticket B6: Search can read files outside the repo through a symlink

In src/bugloc/tools.py, make grep skip any file that resolve() would refuse: a path that leads outside the repo through a symlink, or a secrets file reached under another name. Skipped files give no error, and ordinary files are searched as before.

**Evidence:** Bug report. In a repo, add a symlink to a file outside the repo, and a symlink named notes.txt that points to a .env file, then call grep with a pattern that matches their contents. Expected: no hits from either. Actual: both are read and their matching lines are returned, because grep walks and reads files without the resolve() check that read_file and list_dir use.

**Targets:** none named

## Gate: PASS

Every bug case with repeats on the `anthropic` profile, compared case by case with the baseline. Scored by plain code.

| Measure | Baseline | New |
|---|---|---|
| Runs | 126 | 126 |
| Errored runs | 0 | 0 |
| Score (hit1) | 68% | 67% |
| Cases where every repeat answered and agreed | 39 of 42 | 41 of 42 |
| Mean time per run | 15s | 12s |
| Tokens | 3,623,657, about $0.36 at the input price | 3,511,468, about $0.35 at the input price |

Cases that changed:
- seaborn-2502: right -> wrong (2 of 3 to 0 of 3)

## Held-back cases (report only)

Cases no ticket has used. Nothing passes or fails on this table.

| Measure | Baseline | New |
|---|---|---|
| Runs | 48 | 48 |
| Errored runs | 0 | 0 |
| Score (hit1) | 46% | 54% |
| Cases where every repeat answered and agreed | 14 of 16 | 14 of 16 |
| Mean time per run | 16s | 11s |
| Tokens | 1,356,410, about $0.14 at the input price | 1,231,285, about $0.12 at the input price |

## Plan, as approved

`/Users/dhruvkumar/Documents/spike-research-agent/src/bugloc/tools.py` only, inside the `for f in files:` loop of `grep` (after the existing glob and name filter at line 84, before the read at line 86):
- Call `resolve(repo, str(f.relative_to(repo)))` in a `try`; on `PathEscape`, `continue`. No message, no hit.
- Keep the existing `f.name.startswith(".env")` filter as is, so `.env.example` stays unsearched as today (`resolve()` alone would allow it).
- Keep reading `f` and printing `f.relative_to(repo)`, so hit paths are unchanged. Do not touch `_walk`, `resolve`, `read_file` or `list_dir`.

## Review

By a reviewer agent that saw the ticket and the diff, not the plan.

APPROVE: the diff closes both leaks named in the ticket, ordinary files are searched as before, and the new tests fail without the fix and pass with it.

None blocking.

How I checked: I exported the branch to the scratchpad twice, once with `src/bugloc/tools.py` from `factory`, and ran `tests/test_harness.py` plus a probe script against both. Only `tests/test_harness.py` was run, not the whole suite.

- **Tests without the fix:** `test_grep_skips_symlink_to_file_outside_repo` and `test_grep_skips_symlink_to_secrets_file` fail.
- **Tests with the fix:** all three new tests pass. The third (`test_grep_still_searches_ordinary_files_and_in_repo_links`) also passes without the fix, which is right for a regression guard.
- **Unrelated failures in my copy:** two profile tests failed in both copies only because I did not export `models.yaml`; they are not caused by the diff.
- **Model calls:** none; the new tests use `tmp_path` only.
- **Probe, now blocked:** absolute and relative symlinks to an outside file, a chained link (`chain.txt -> notes.txt -> .env`), a link to `.env.local` from a subdirectory, a broken link, and a link loop back into the repo. All are skipped silently, with no error text.
- **Probe, unchanged:** `grep` with `path=` pointing straight at a bad link still returns the existing `error:` string from the root `resolve()` call. An in-repo link to an ordinary file is still searched.

Remaining ways content can still be reached. `resolve()` does not refuse any of these, so they are outside the ticket's wording ("skip any file that resolve() would refuse") and are not caused by the diff:

1. `src/bugloc/tools.py:17-24`: hard links are invisible to `resolve()`. In the probe, `hard.txt` hard-linked to `.env` and `hardout.txt` hard-linked to an outside file both returned their `SECRET_KEY` lines from `grep`.
2. `tools.py:22` and `tools.py:84`: the `.env` name check is case-sensitive, but the default macOS filesystem is not. `read_file(".ENV")` returned the contents of `.env`, and a file named `.ENV.bak` is both grepped and readable.
3. `tools.py:27-32` with `tools.py:88`: a symlink at the repo root pointing into a skipped directory is searched. `gitlink.txt -> .git/config` returned its line, because the walk filters `SKIP_DIRS` on the link's own path and `resolve()` allows anything inside the repo.
4. `tools.py:88-92`: the check resolves `f`, but the read then opens `f` again, not the resolved path. A link swapped between the two calls would be read. This only matters if the repo is being changed while it is searched; reading the path returned by `resolve()` would close it.

Items 1 to 3 are worth a follow-up ticket against `resolve()` itself.

## What merging does

- Adds the code change and its unit tests.
- Leaves the baseline as it is. This run scored 67% against 68%, inside the allowance, and the higher bar is kept.
- Adds the run record in `factory/runs/B6/` (plan, review, gate results, status).

Traces of the gate run are in LangSmith under the tag `ticket:B6`.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
