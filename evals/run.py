"""Run the eval cases and score them with plain code.

    uv run python -m evals.run [--profile ollama] [--repeat 3] [--case ID ...]

Each case runs on its own clone at the pinned ref, so the source repo is never touched.
Results append to evals/results/<timestamp>-<profile>.jsonl as each run finishes."""

import argparse
import json
import os
import subprocess
import time
from datetime import datetime
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CLONES = ROOT / ".spike" / "eval-repos"


def checkout(case: dict) -> Path | None:
    """Clone the case's repo at its ref (cached). Returns None if a local repo is missing."""
    dest = CLONES / f"{case['id']}-{case['ref']}"
    if dest.exists():
        return dest
    CLONES.mkdir(parents=True, exist_ok=True)
    repo = case["repo"]
    run = lambda *a: subprocess.run(a, check=True, capture_output=True, text=True)
    if "://" in repo or repo.startswith("git@"):
        run("git", "clone", "-q", "--depth", "1", "--branch", case["ref"], repo, str(dest))
    else:
        src = Path(repo).expanduser()
        if not (src / ".git").exists():
            return None
        run("git", "clone", "-q", "--shared", str(src), str(dest))
        run("git", "-C", str(dest), "checkout", "-q", case["ref"])
    return dest


def run_case(case: dict, repo: Path) -> dict:
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
    from langgraph.types import Command

    from spike_agent.cli import CHECKPOINT_TYPES
    from spike_agent.graph import build

    from .score import score

    serde = JsonPlusSerializer(allowed_msgpack_modules=CHECKPOINT_TYPES)
    graph = build(checkpointer=InMemorySaver(serde=serde))
    cfg = {"configurable": {"thread_id": "eval"}}
    t0 = time.monotonic()
    error, values = None, {}
    try:
        inp = {"hypothesis": case["hypothesis"], "repo_path": str(repo)}
        while True:
            graph.invoke(inp, cfg)
            snap = graph.get_state(cfg)
            if not any(t.interrupts for t in snap.tasks):
                break
            inp = Command(resume={"approve": "all"})
        values = snap.values
    except Exception as e:  # noqa: BLE001 - a crashed run is a result, not a harness failure
        error = f"{type(e).__name__}: {e}"[:300]
        values = graph.get_state(cfg).values
    verdict = values.get("verdict")
    row = score(case, repo, verdict.call if verdict else None, values.get("evidence", []))
    row.update(case=case["id"], expected=case["expected_call"], error=error,
               claims=len(values.get("claims", [])), seconds=round(time.monotonic() - t0, 1))
    return row


def fmt(v) -> str:
    return "-" if v is None else f"{v:.0%}" if isinstance(v, float) and v <= 1 else str(v)


def main():
    p = argparse.ArgumentParser(prog="evals.run")
    p.add_argument("--profile", help="models.yaml profile (default: its `profile:` line)")
    p.add_argument("--repeat", type=int, default=3)
    p.add_argument("--case", action="append", help="case id; repeat the flag for several")
    a = p.parse_args()
    if a.profile:
        os.environ["SPIKE_PROFILE"] = a.profile  # must be set before spike_agent.config loads

    from .score import summarise

    cases = yaml.safe_load((HERE / "cases.yaml").read_text())
    if a.case:
        cases = [c for c in cases if c["id"] in a.case]
    profile = a.profile or yaml.safe_load((ROOT / "models.yaml").read_text())["profile"]
    out = HERE / "results" / f"{datetime.now():%Y%m%d-%H%M%S}-{profile}.jsonl"
    out.parent.mkdir(exist_ok=True)

    rows: list[dict] = []
    for case in cases:
        repo = checkout(case)
        if repo is None:
            print(f"skip {case['id']}: {case['repo']} is not a git checkout on this machine")
            continue
        for n in range(1, a.repeat + 1):
            row = run_case(case, repo) | {"profile": profile, "repeat": n}
            rows.append(row)
            with out.open("a") as f:
                f.write(json.dumps(row) + "\n")
            print(f"{case['id']} #{n}: {row['call']} (expected {row['expected']}) "
                  f"{row['seconds']:.0f}s" + (f"  ERROR {row['error']}" if row["error"] else ""),
                  flush=True)

    cols = ["call_match", "stability", "anchor_recall", "citation_validity", "unclear_rate"]
    print(f"\nprofile {profile}, {a.repeat} run(s) per case\n")
    print(f"{'case':24} {'expected':12} " + " ".join(f"{c:>17}" for c in cols) + "  secs  calls")
    for case in cases:
        mine = [r for r in rows if r["case"] == case["id"]]
        if not mine:
            continue
        s = summarise(mine)
        print(f"{case['id']:24} {case['expected_call']:12} "
              + " ".join(f"{fmt(s[c]):>17}" for c in cols)
              + f"  {s['seconds']:4.0f}  {s['calls']}")
    if rows:
        s = summarise(rows)
        print(f"{'ALL':24} {'':12} " + " ".join(f"{fmt(s[c]):>17}" for c in cols)
              + f"  {s['seconds']:4.0f}  contradictions={s['contradictions']}"
              f" worker_errors={s['worker_errors']}")
    print(f"\nresults: {out}")


if __name__ == "__main__":
    main()
