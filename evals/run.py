"""Run the eval cases and score them with plain code.

    uv run python -m evals.run [--profile ollama] [--repeat 3] [--subset quick]
                               [--source NAME ...] [--case ID ...] [--resume FILE]

Sources: click, httpx, fea-bench, nocode-bench, ticketing. A --case id may be a pair
name, which selects both of its sides. --subset picks a fixed selection from cases.SUBSETS.

Each case runs on its own clone at the pinned ref, so the source repo is never touched.
Scores append to evals/results/<timestamp>-<profile>.jsonl as each run finishes, and what
the run said (repo map, claims, proof, reasons) to <same name>-details.jsonl beside it.
--resume FILE carries on a stopped run: finished case and repeat numbers are skipped.

A long run stalls when a laptop sleeps; on macOS start it with `caffeinate -i`."""

import argparse
import json
import os
import time
import uuid
from datetime import datetime
from pathlib import Path

import yaml

from .cases import SUBSETS, checkout, load_cases, select

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def run_case(case: dict, repo: Path, repeat: int = 1) -> tuple[dict, dict]:
    """One run: (score row, details of what the run said)."""
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
    from langgraph.types import Command

    from spike_agent.cli import CHECKPOINT_TYPES
    from spike_agent.config import run_config
    from spike_agent.graph import build

    from .score import score

    serde = JsonPlusSerializer(allowed_msgpack_modules=CHECKPOINT_TYPES)
    graph = build(checkpointer=InMemorySaver(serde=serde))
    # One thread per run, labelled so traces can be filtered by case, source or expected call.
    cfg = run_config(f"eval-{case['id']}-{repeat}-{uuid.uuid4().hex[:8]}",
                     name=f"eval:{case['id']}", tags=("eval", f"source:{case['source']}"),
                     case=case["id"], source=case["source"],
                     expected=case["expected_call"], repeat=repeat)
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
    row.update(case=case["id"], source=case["source"], expected=case["expected_call"], error=error,
               claims=len(values.get("claims", [])), map_attempts=values.get("map_attempts"),
               doc_conflicts=len(verdict.doc_conflicts) if verdict else 0,
               doc_mismatches=len(verdict.doc_mismatches) if verdict else 0,
               **suggestion_counts(values.get("suggestion")),
               alternative_call=alternative_call(values.get("alternative")),
               seconds=round(time.monotonic() - t0, 1))
    return row, details(case, repeat, values, error)


def suggestion_counts(s) -> dict:
    """Counts only: whether the advice is good is not something code can score."""
    if s is None:
        return {"suggestion_kept": None, "suggestion_dropped": None}
    return {"suggestion_kept": len(s.blockers) + len(s.approach), "suggestion_dropped": s.dropped}


def alternative_call(alt) -> str | None:
    """None when no alternative was offered, "untested" when only proposed, else its call."""
    if alt is None:
        return None
    return alt.call or "untested"


def details(case: dict, repeat: int, values: dict, error: str | None) -> dict:
    """What the run said, kept so a wrong call can be traced to a claim or a check."""
    verdict = values.get("verdict")
    return {
        "case": case["id"], "repeat": repeat, "expected": case["expected_call"],
        "hypothesis": case["hypothesis"], "error": error,
        "repo_map": values.get("repo_map"),
        "claims": [c.model_dump(include={"id", "text", "critical", "approved", "plan", "grounding",
                                         "doc_ref", "doc_decision"})
                   for c in values.get("claims", [])],
        "evidence": [e.model_dump(include={"claim_id", "result", "proof", "doc_mismatch"})
                     for e in values.get("evidence", [])],
        "docs": [f"{d['path']}:{d['line']} {d['heading']}" for d in values.get("docs") or []],
        "verdict": verdict.model_dump() if verdict else None,
        "suggestion": s.model_dump() if (s := values.get("suggestion")) else None,
        "alternative": alt.model_dump() if (alt := values.get("alternative")) else None,
    }


def load_done(path: Path, profile: str, on: str) -> list[dict]:
    """Rows already in a results file being resumed. Refuses a file from other settings,
    since mixing profiles or features in one file would make its summary meaningless."""
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    other = {(r["profile"], r["features"]) for r in rows} - {(profile, on)}
    if other:
        raise SystemExit(f"{path.name} holds runs for {sorted(other)}, not ({profile!r}, {on!r}); "
                         "pass the matching --profile and --features, or start a new run")
    return rows


def fmt(v) -> str:
    return "-" if v is None else f"{v:.0%}" if isinstance(v, float) and v <= 1 else str(v)


def main():
    p = argparse.ArgumentParser(prog="evals.run")
    p.add_argument("--profile", help="models.yaml profile (default: its `profile:` line)")
    p.add_argument("--repeat", type=int, default=3)
    p.add_argument("--case", action="append", help="case or pair id; repeat the flag for several")
    p.add_argument("--source", action="append", help="only cases from this source; repeatable")
    p.add_argument("--subset", choices=sorted(SUBSETS), help="a fixed selection of cases")
    p.add_argument("--resume", type=Path, help="results file of a stopped run to carry on")
    p.add_argument("--features", help='optional steps for this run, e.g. "grounding,docs"; '
                                      '"" for none (default: models.yaml `features:`)')
    a = p.parse_args()
    if a.profile:
        os.environ["SPIKE_PROFILE"] = a.profile  # must be set before spike_agent.config loads
    if a.features is not None:
        os.environ["SPIKE_FEATURES"] = a.features

    from spike_agent.config import feature_labels, tracing_notice

    from .score import summarise

    on = "+".join(feature_labels()) or "none"
    if notice := tracing_notice():
        print(notice, flush=True)

    cases = load_cases()
    if a.subset:
        cases = select(cases, SUBSETS[a.subset])
    if a.source:
        cases = [c for c in cases if c["source"] in a.source]
    if a.case:
        cases = select(cases, a.case)
    profile = a.profile or yaml.safe_load((ROOT / "models.yaml").read_text())["profile"]
    if a.resume:
        out = a.resume
        rows = load_done(out, profile, on)
        print(f"resuming {out.name}: {len(rows)} run(s) already done", flush=True)
    else:
        out = HERE / "results" / f"{datetime.now():%Y%m%d-%H%M%S}-{profile}.jsonl"
        out.parent.mkdir(exist_ok=True)
        rows = []
    notes = out.with_name(f"{out.stem}-details.jsonl")
    done = {(r["case"], r["repeat"]) for r in rows}

    for case in cases:
        repo = checkout(case)
        if repo is None:
            print(f"skip {case['id']}: {case['repo']} is not a git checkout on this machine")
            continue
        for n in range(1, a.repeat + 1):
            if (case["id"], n) in done:
                continue
            row, said = run_case(case, repo, n)
            row |= {"profile": profile, "features": on, "repeat": n}
            rows.append(row)
            with out.open("a") as f:
                f.write(json.dumps(row) + "\n")
            with notes.open("a") as f:
                f.write(json.dumps(said) + "\n")
            print(f"{case['id']} #{n}: {row['call']} (expected {row['expected']}) "
                  f"{row['seconds']:.0f}s" + (f"  ERROR {row['error']}" if row["error"] else ""),
                  flush=True)

    cols = ["call_match", "stability", "anchor_recall", "citation_validity", "unclear_rate"]
    print(f"\nprofile {profile}, features {on}, {a.repeat} run(s) per case\n")
    width = max([24] + [len(c["id"]) for c in cases])
    print(f"{'case':{width}} {'expected':12} " + " ".join(f"{c:>17}" for c in cols) + "  secs  calls")
    for case in cases:
        mine = [r for r in rows if r["case"] == case["id"]]
        if not mine:
            continue
        s = summarise(mine)
        print(f"{case['id']:{width}} {case['expected_call']:12} "
              + " ".join(f"{fmt(s[c]):>17}" for c in cols)
              + f"  {s['seconds']:4.0f}  {s['calls']}")
    groups = {src: [r for r in rows if r["source"] == src] for src in dict.fromkeys(r["source"] for r in rows)}
    for name, mine in [*groups.items(), ("ALL", rows)]:
        if not mine or (name != "ALL" and len(groups) < 2):
            continue
        s = summarise(mine)
        print(f"{name:{width}} {'':12} " + " ".join(f"{fmt(s[c]):>17}" for c in cols)
              + f"  {s['seconds']:4.0f}  contradictions={s['contradictions']}"
              f" worker_errors={s['worker_errors']}")
    print(f"\nresults: {out}\ndetails: {notes}")


if __name__ == "__main__":
    main()
