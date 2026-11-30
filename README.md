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
| `map_repo` | An agent with read tools maps the files, models and routes the idea touches. Retried once if the model fails | Yes |
| `extract_claims` | Turns the idea into 3 to 6 claims that reading code can settle | Yes |
| `plan_checks` | Writes a plan for checking each claim | Yes |
| `approve_plan` | Pauses and shows you every planned check before anything runs | No |
| `read_check` | One read-only agent per claim, in parallel, returns proof and a result | Yes |
| `merge_evidence` | Combines results; disagreeing results for one claim become unclear | No |
| `verdict` | Applies a fixed rule for the call, then a model writes up reasons and gaps | Rule + write-up |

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

The target repo needs at least one commit. At the approval step, press Enter to approve every check, or type something like `approve c1 c3 drop c2`. Runs are saved to `.spike/checkpoints.sqlite`, so an interrupted run can be resumed by its thread id.

## Configuration: `models.yaml`

**Profiles.** Each node has a `provider`, `model` and `effort`. Two profiles ship, `ollama` and `anthropic`. The `profile:` line picks one, and `SPIKE_PROFILE` overrides it for a single run.

**Features.** Optional steps, all off by default until the evals show they help. With a feature off, every prompt and schema is exactly as without it, so runs stay comparable.

| Feature | Adds | What it does |
|---|---|---|
| `grounding` | `index_repo`, `ground_claims` | Builds an index of every Python class, function and field, then notes on each claim where the names it uses are defined, or that they appear nowhere |
| `docs` | `collect_docs` | Collects the README and other `.md`/`.rst` sections that share words with the idea, or (at half weight) with the files and models the repo map found (no model call; runs after `map_repo`). `extract_claims`, `plan_checks` and `read_check` then see them: docs can raise claims, but the code settles them. An idea that goes against a documented decision is flagged ("reverses a documented decision", "docs and code disagree") and never changes the call |
| `suggestion` | `suggest` | After the verdict, one model call gives blockers, an approach that fits the project's docs and code, and a next step. Items that don't cite a real `path:line` are dropped by code. Never changes the call |
| `alternative` | `alternative` | Only when the call isn't go: one model call names the goal (or uses `spike run --goal "..."`) and one other idea toward it, with cited reasons. `alternative=propose` shows it untested; `alternative=check` also checks it the same way as the original (claims, read checks, the same call rule), auto-approved and one level deep. `check` roughly doubles the cost of a no-go run |

Turn them on for one run with `SPIKE_FEATURES="grounding,docs,suggestion,alternative=check"`.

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
uv run python -m evals.run --subset quick --repeat 1 # 12 fixed cases, about 2.5 hours locally
uv run python -m evals.run --source click           # run one source, 3 repeats per case
uv run python -m evals.run --profile anthropic --features "grounding,docs"
uv run python -m evals.run --resume evals/results/<file>.jsonl   # carry on a stopped run
```

The full set takes about 9 hours per repeat on a local model. `--subset quick` runs one pair from each public source plus four ticketing cases, always the same 12, so short runs can be compared. A long run stalls when a laptop sleeps; on macOS prefix the command with `caffeinate -i`.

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
- **contradictions** and **worker errors**: labels that disagree with their own proof, and checks that crashed

Each case runs on its own clone under `.spike/eval-repos/`, so source repos are never touched. Scores go to `evals/results/` as JSON lines. Beside each scores file, a `-details.jsonl` file keeps what every run said (repo map, claims, proof and verdict reasons), so a wrong call can be traced to the claim or check that caused it.

## Known limits

- **Local models make mistakes the guards only partly catch.** On `gpt-oss:20b`, claims have named code that does not exist and checks have mislabelled their own proof. The verdict is more reliable on Claude.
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
  cli.py              spike run / spike resume
  nodes/              one file per step
evals/
  cases.yaml          cases and pairs
  cases.py            loads cases and prepares a clone per case
  run.py, score.py    runner and scoring
  verify.py           label checker
  patches/            feature patches for the benchmark cases
tests/test_core.py    unit tests, no model calls
models.yaml           profiles and features
```

## Tests

```sh
uv run pytest
```
