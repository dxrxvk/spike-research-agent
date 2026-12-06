# Software factory demo

Two things live here:

- **A bug localiser.** Give it a bug report and a repo, and it names the file and function
  that most likely need to change. It only reads the repo.
- **A factory.** A staged line that changes the bug localiser one ticket at a time: a ticket
  goes in and a pull request comes out, and only if the change passes a gate on the evals.

## Setup

Requires Python 3.13 and [uv](https://docs.astral.sh/uv/).

```sh
uv sync
cp .env.example .env   # only needed for the anthropic profile or LangSmith tracing (off by default)
```

**Claude.** Put `ANTHROPIC_API_KEY` in `.env` and run with `--profile anthropic`. The gate
runs on this profile.

**Local models.** Install [Ollama](https://ollama.com) and pull the model named in
`models.yaml`:

```sh
ollama pull gpt-oss:20b
```

## Bug localiser

```bash
uv run bugloc run --repo path/to/checkout --issue report.txt --profile anthropic
```

It prints up to three files, most likely first, the function to change and its reasoning.

The code is in `src/bugloc/`:

- `agent.py`: the prompt, the answer format and the check of the answer against the repo.
  Names that are not files are dropped, and if the first name is not a file the agent is
  asked once more.
- `harness.py`: one read-only agent with a tool-call limit, a structured answer and one retry.
- `tools.py`: `list_dir`, `read_file` and `grep`, confined to the target repo. Files that may
  hold secrets (`.env`) are not readable.
- `config.py`: the model profiles and the tracing switch.

### Configuration: `models.yaml`

Each profile sets the `provider`, `model` and `effort` of the localiser's one model step,
`locate`. The `profile:` line picks the default, and `--profile` or `BUGLOC_PROFILE`
overrides it for a single run.

### Tracing with LangSmith

Tracing is off by default. To turn it on, set these in `.env`:

```sh
LANGSMITH_TRACING=true
LANGSMITH_API_KEY=<your key>
LANGSMITH_PROJECT=spike-research-agent
```

Each eval run then appears in LangSmith as one trace named `bugloc:<case>#<repeat>`, with
every model call and tool call nested inside it. Runs are tagged `case:<id>`,
`profile:<name>`, and `ticket:<id>` for a factory gate run or `baseline` otherwise.

A trace uploads every prompt, which includes the code the agent reads from the target repo.
That applies on a local model too, so a local run is only fully local while tracing is off.
The eval runner prints a line at the start of any run that is being traced.

## Evals

Evals are in `bugloc_evals/`. `mine.py` builds cases from merged fix pull requests: the issue
text is the input, the commit before the fix is the repo state, and the files the fix touched
are the answer. `run.py` runs the cases and scores them in plain code (`hit1`: the first file
named is one the fix touched). `verify.py` checks every case without a model. `repos.py`
keeps a clone of each case's repo at its commit under `.bugloc/eval-repos/`.

- `cases.json`: the 42 cases the gate runs. They were chosen by screening 153 mined cases
  once each: 18 the agent got wrong and 24 it got right, spread across twelve repos. None
  names the answer file in its issue text.
- `heldout.json`: 16 more cases (8 wrong, 8 right at screening) that no ticket uses. Run
  them by hand with `--cases bugloc_evals/heldout.json` to check that a gain is real.
- `pool/`: the mined pool, the screening run and the first, easier 30-case set.

```bash
uv run python -m bugloc_evals.verify
uv run python -m bugloc_evals.run --profile anthropic --repeat 3 --workers 3
```

## Factory

Changes to the bug localiser go through a staged line, one ticket at a time. Tickets live in
`factory/backlog.yaml`.

```
ticket → plan → you approve → build (own worktree) → fast checks → review → gate → pull request → you merge
```

A ticket goes in and a pull request comes out. The pull request holds the code change, the
new baseline and the run record, and its description is built in plain code
(`factory/pr.py`) from the gate's score table, the cases that changed, the held-back report
and the review. Merging it on GitHub is the second approval. A ticket that fails the gate
gets no pull request.

| Stage | Who | Time |
|---|---|---|
| Plan | `factory-planner` agent, read-only | minutes |
| Build | `factory-builder` agent, in `.claude/worktrees/<ticket>` | minutes |
| Fast checks | `factory/gate.py fast`: unit tests, eval cases still valid, no protected file in the diff | seconds |
| Review | `factory-reviewer` agent, sees only the ticket and the diff | minutes |
| Gate | `factory/gate.py gate`: all 42 bug cases with 3 repeats on Claude, against the saved baseline | about 10 minutes, about $0.40 |

In Claude Code, `/factory B1` runs the line and stops at the two approvals, and
`/factory resume B1` carries on after a break. The gate stages are plain code and also run
by hand:

```bash
uv run python -m factory.gate fast --ticket B1 --worktree .claude/worktrees/B1
uv run python -m factory.gate gate --ticket B1 --worktree .claude/worktrees/B1
uv run python -m factory.compare factory/baseline/bugloc-anthropic.jsonl NEW.jsonl --metric hit1 --target CASE
```

A case counts as right when more than half of its repeats name the right file first. A change
passes the gate when:

- the run covers the same cases and repeats as the baseline;
- errored runs do not rise and the overall score does not fall;
- no case outside the ticket's targets that was right on every baseline repeat goes wrong
  (a case right on only some repeats can flip by chance, so it counts through the score);
- every case the ticket names as a target ends up right.

The paths in `factory/protected.txt` (eval cases, runners, scoring, `models.yaml`, the factory
itself) are off limits to a ticket. A failed stage goes back to the builder once; a second
failure stops the line. The pull request carries the gate's results as the new baseline when
they score at least as high as the current one; the baseline never moves down. Records of
each ticket are kept in `factory/runs/<ticket>/`.

`factory/runs/T1/` is the record of the first ticket, which went through the line against the
local model and failed its run by one.

## Known limits

- **Local models make mistakes the checks only partly catch.** On `gpt-oss:20b`, 11 of 30
  runs errored where Claude had none on the same harness, which is why the gate runs on Claude.
- **Many remaining misses are judgement calls.** Some bugs have more than one defensible
  place for the fix, and the answer key records only the one the maintainers chose.
- **Cases are Python repos only.**

## Project layout

```
src/bugloc/           the bug localiser: agent, harness, tools, config, cli
bugloc_evals/         cases, held-back cases, the runner, the case checker and the miner
factory/
  backlog.yaml        tickets: open, closed and parked
  gate.py             fast checks and the gate
  compare.py          the pass rule and the score table
  pr.py               builds the pull request description
  protected.txt       paths a ticket may not touch
  baseline/           the score to beat
  runs/               one record per ticket
.claude/agents/       planner, builder, tester and reviewer
.claude/skills/factory/  the `/factory <ticket>` stages
tests/                unit tests, no model calls
models.yaml           the model for each profile
```

## Tests

```sh
uv run pytest
```
