# Spike agent

Give it an idea and a codebase. It reads the code and returns a verdict of **go**, **no-go** or **needs-first**, with the file and line behind each reason.

It is a [LangGraph](https://langchain-ai.github.io/langgraph/) pipeline that only reads the repo. Nothing in the target repo is written or executed.

## How it works

```
intake → map_repo → extract_claims → plan_checks → approve_plan → read_check (one per claim) → merge_evidence → verdict
```

| Step | What it does | Model call |
|---|---|---|
| `intake` | Checks the repo is a git checkout and pins the run to its current commit | No |
| `map_repo` | An agent with read tools maps the files, models and routes the idea touches | Yes |
| `extract_claims` | Turns the idea into 3 to 6 claims that reading code can settle. Claims about running tests are dropped, and one claim is always critical | Yes |
| `plan_checks` | Writes a plan for checking each claim | Yes |
| `approve_plan` | Pauses and shows you every planned check before anything runs | No |
| `read_check` | One read-only agent per claim, in parallel, returns proof and a result | Yes |
| `merge_evidence` | Combines results; disagreeing results for one claim become unclear | No |
| `verdict` | Applies a fixed rule for the call, then a model writes up reasons and gaps | Rule + write-up |

`map_repo`, `extract_claims`, `plan_checks` and each `read_check` are retried once if the model returns something unusable. One bad reply in the opening steps would end the run, and one crashed check is enough to turn a go into needs-first.

Each check writes its proof, then a one-sentence conclusion, then a label. When the label and the conclusion disagree, the conclusion decides and the evidence is flagged.

The call itself is a rule in `nodes/verdict.py`, so a persuasive write-up cannot change it:

- any critical claim fails → **no-go**
- any other claim fails or is unclear → **needs-first**
- otherwise → **go**

## Setup

Requires Python 3.13 and [uv](https://docs.astral.sh/uv/).

```sh
uv sync
cp .env.example .env   # only needed for the anthropic profile or LangSmith tracing (off by default)
```

**Local models (default).** Install [Ollama](https://ollama.com) and pull the model named in `models.yaml`:

```sh
ollama pull gpt-oss:20b
```

**Claude.** Put `ANTHROPIC_API_KEY` in `.env` and run with `SPIKE_PROFILE=anthropic`.

## Usage

```sh
uv run spike run --repo ~/code/my-project "Bookings can be linked to more than one event without a migration"
uv run spike run --repo ~/code/my-project --rfc proposal.md
uv run spike resume <thread-id>
```

The target repo needs at least one commit. At the approval step, press Enter to approve every check, or type something like `approve c1 c3 drop c2`. Add `--approve-all` to `run` or `resume` to skip the question for unattended runs. Runs are saved to `.spike/checkpoints.sqlite`, so an interrupted run can be resumed by its thread id.

### Rechecking saved ideas

```sh
uv run spike recheck --repo ~/code/my-project --ideas ideas/
uv run spike recheck --repo ~/code/my-project --ideas ideas/ --force
```

`recheck` re-runs every idea in a folder (one `.md` file per idea) with all checks approved, and reports any verdict that changed since the last recheck. An idea is skipped when its text is unchanged and none of the files its last repo map named have changed between that run's commit and `HEAD`; `--force` runs every idea. The skip rule only looks at committed code and the files the last map listed, so uncommitted edits or new files elsewhere do not trigger a rerun.

History is kept in this project at `.spike/recheck/<repo name>.jsonl`, never in the target repo. The command exits 1 when a verdict changed or an idea failed to reach a verdict, so a cron job or CI step can alert on either.

## Configuration: `models.yaml`

**Profiles.** Each node has a `provider`, `model` and `effort`. Two profiles ship, `ollama` and `anthropic`. The `profile:` line picks one, and `SPIKE_PROFILE` overrides it for a single run.

**Features.** Optional steps that make no model calls. Both are off by default until the evals show they help.

| Feature | Adds | What it does |
|---|---|---|
| `grounding` | `index_repo`, `ground_claims` | Builds an index of every Python class, function and field, then notes on each claim where the names it uses are defined, or that they appear nowhere |
| `docs` | `collect_docs` | Collects the README and other `.md`/`.rst` sections that share words with the idea. Collected only for now; later steps will read them |

Turn them on for one run with `SPIKE_FEATURES="grounding,docs"`.

## Tracing with LangSmith

Tracing is off by default. To turn it on, set these in `.env`:

```sh
LANGSMITH_TRACING=true
LANGSMITH_API_KEY=<your key>
LANGSMITH_PROJECT=spike-research-agent
```

Every run then appears in LangSmith as one trace with each step, model call and tool call nested inside it. Runs are tagged so they can be filtered:

- `profile:ollama` or `profile:anthropic`, and `feature:<name>` for each feature that was on
- CLI runs carry the target repo's folder name as metadata
- eval runs are named `eval:<case id>` and tagged `eval` and `source:<name>`, with the case, expected call and repeat number as metadata

A trace uploads every prompt, which includes the code the agent reads from the target repo. That applies on the `ollama` profile too, so a local-model run is only fully local while tracing is off. The CLI prints a line at the start of any run that is being traced.

## Evals

Scores come from plain code. No model judges a result.

```sh
uv run python -m evals.verify                       # check every case's label by code search
uv run python -m evals.run --subset mini --repeat 1  # 6 fixed cases, about 40 minutes locally
uv run python -m evals.run --subset quick --repeat 1 # 12 fixed cases, about 80 minutes locally
uv run python -m evals.run --source click           # run one source, 3 repeats per case
uv run python -m evals.run --profile anthropic --features "grounding,docs"
uv run python -m evals.run --resume evals/results/<file>.jsonl   # carry on a stopped run
```

The full set takes about 9 hours per repeat on a local model. `--subset quick` runs one pair from each public source plus four ticketing cases, always the same 12, so short runs can be compared. `--subset mini` is six of those (three go, three no-go) for a fast check that a change has not broken anything; each case is worth 17 points, so it cannot show small differences. Times assume mains power: on a low battery a run takes roughly twice as long. A long run stalls when a laptop sleeps; on macOS prefix the command with `caffeinate -i`.

`evals/cases.yaml` holds 47 cases across five sources:

| Source | Cases | Where the answers come from |
|---|---|---|
| `click` | 10 | pallets/click changelog, judged at the version before and after a change |
| `httpx` | 8 | encode/httpx changelog, same method |
| `fea-bench` | 8 | Feature pull requests from [FEA-Bench](https://huggingface.co/datasets/microsoft/FEA-Bench) |
| `nocode-bench` | 8 | Tasks from NoCode-bench, now [Doc2Feat-bench](https://huggingface.co/datasets/Doc2Feat-bench/Doc2Feat-bench_Verified) |
| `ticketing` | 13 | A private repo's own pull request history. Skipped when that repo is not on the machine |

Most cases are **pairs**: one statement judged at two versions of the same repo, expected go where the feature exists and no-go where it does not. `evals.verify` confirms each label by searching the code at both versions.

Each run reports:

- **call match**: the verdict equals the expected call
- **stability**: how often repeats of a case agree
- **anchor recall**: the evidence cites the lines that hold the real reason
- **citation validity**: cited `path:line` references exist
- **unclear rate**: share of checks that could not decide
- **contradictions** and **worker errors**: labels that disagreed with their own conclusion (the conclusion decides), and checks that still crashed after a retry

Each case runs on its own clone under `.spike/eval-repos/`, so source repos are never touched. Scores go to `evals/results/` as JSON lines. Beside each scores file, a `-details.jsonl` file keeps what every run said (repo map, claims, proof and verdict reasons), so a wrong call can be traced to the claim or check that caused it.

## Known limits

- **Local models make mistakes the guards only partly catch.** On `gpt-oss:20b`, claims have named code that does not exist and checks have mislabelled their own proof or returned malformed replies. The verdict is more reliable on Claude.
- **Local runs are slow.** One run takes 13 to 20 minutes on a laptop, because Ollama handles one request at a time.
- **The symbol index covers Python only.** Other languages get a text search.
- **The index is cached per commit.** With uncommitted changes in the target repo, it can describe older code than the checks read.
- **Doc selection is by shared words.** A section that states a relevant rule in different words is missed.

## Project layout

```
src/spike_agent/
  graph.py            the pipeline and its optional steps
  config.py           profiles, features, model setup
  agents.py           the shared read-only agent used by map_repo and read_check
  tools.py            list_dir, read_file and grep, confined to the target repo
  state.py            Claim, Evidence, Verdict and the run state
  cli.py              spike run / spike resume / spike recheck
  recheck.py          re-runs saved ideas and reports changed verdicts
  nodes/              one file per step
evals/
  cases.yaml          cases and pairs
  cases.py            loads cases and prepares a clone per case
  run.py, score.py    runner and scoring
  verify.py           label checker
  patches/            feature patches for the benchmark cases
tests/                unit tests, no model calls
models.yaml           profiles and features
```

## Tests

```sh
uv run pytest
```

## Bug localiser

The product the factory now works on. Give it a bug report and a repo, and it names the file
and function that most likely need to change. It only reads the repo.

```bash
uv run bugloc run --repo path/to/checkout --issue report.txt --profile anthropic
```

The code is `src/bugloc/agent.py`: one read-only agent on the same harness as the spike
agent's read checks. Its model is the `locate` entry of each profile in `models.yaml`.

Evals are in `bugloc_evals/`. `mine.py` builds cases from merged fix pull requests: the issue
text is the input, the commit before the fix is the repo state, and the files the fix touched
are the answer. `run.py` runs the cases and scores them in plain code (`hit1`: the first file
named is one the fix touched). `verify.py` checks every case without a model.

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

The spike agent described above is parked: its code and evals stay in the repo, and the
factory no longer gates on them.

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
