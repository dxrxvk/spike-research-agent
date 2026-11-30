"""spike run --repo PATH "hypothesis"   |   spike resume THREAD_ID

Scripted runs persist to .spike/checkpoints.sqlite so an interrupted run can be resumed,
inspected or forked later (time travel for the talk)."""

import argparse
import json
import sqlite3
import sys
import uuid
from pathlib import Path

from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from .config import ROOT, run_config, tracing_notice
from .graph import build

DB = ROOT / ".spike" / "checkpoints.sqlite"

# State models that checkpoints may contain. LangGraph will refuse to load unlisted types,
# which would break `spike resume`. Add any new model stored in SpikeState here.
CHECKPOINT_TYPES = [("spike_agent.state", n)
                    for n in ("Claim", "Evidence", "Challenge", "Verdict", "Suggestion", "Alternative")]


def _graph():
    DB.parent.mkdir(exist_ok=True)
    conn = sqlite3.connect(DB, check_same_thread=False)
    serde = JsonPlusSerializer(allowed_msgpack_modules=CHECKPOINT_TYPES)
    return build(checkpointer=SqliteSaver(conn, serde=serde))


def _ask(claims: list[dict]) -> dict:
    print("\nPlanned checks (nothing has run yet):")
    for c in claims:
        flag = "CRITICAL " if c["critical"] else ""
        print(f"\n  [{c['id']}] {flag}{c['check'].upper()}: {c['text']}\n      from: {c['source']}"
              f"\n      plan: {c['plan']}")
    print("\nEnter to approve all, or e.g. `approve c1 c3 drop c2`, or a JSON decision.")
    raw = input("> ").strip()
    if not raw:
        return {"approve": "all"}
    if raw.startswith("{"):
        return json.loads(raw)
    decision, key = {"approve": [], "drop": []}, None
    for tok in raw.split():
        if tok in decision:
            key = tok
        elif key:
            decision[key].append(tok)
    return decision


def _drive(graph, config, inp):
    while True:
        graph.invoke(inp, config)
        snap = graph.get_state(config)
        pending = [i for t in snap.tasks for i in t.interrupts]
        if not pending:
            break
        inp = Command(resume=_ask(pending[0].value["claims"]))
    _print(snap.values)


def _print(values: dict):
    v = values.get("verdict")
    if not v:
        print("No verdict.")
        return
    print(f"\nVERDICT: {v.call.upper()}   (repo @ {values['git_sha'][:10]})")
    print("\nReasons:", *[f"  - {r}" for r in v.reasons], sep="\n")
    print("\nGaps:", *[f"  - {g}" for g in v.gaps], sep="\n")
    print(f"\nCheapest next experiment: {v.next_experiment}")
    if v.doc_conflicts or v.doc_mismatches:
        print("\nFlags (shown for you to judge; they do not change the call):",
              *[f"  - {f}" for f in v.doc_conflicts + v.doc_mismatches], sep="\n")
    if s := values.get("suggestion"):
        print("\nSuggestion (advice; every item cites code or docs):")
        print(*[f"  blocker: {b}" for b in s.blockers], *[f"  approach: {a}" for a in s.approach],
              f"  next step: {s.next_step}", sep="\n")
        if s.dropped:
            print(f"  ({s.dropped} uncited item(s) dropped)")
    print("\nEvidence:")
    _evidence(values.get("evidence", []))
    if alt := values.get("alternative"):
        status = f"checked: {alt.call.upper()}" if alt.call else "untested"
        print(f"\nAlternative ({status}):\n  goal{' (inferred)' if alt.goal_inferred else ''}: {alt.goal}"
              f"\n  idea: {alt.idea}", *[f"  why: {w}" for w in alt.why], sep="\n")
        if alt.claims:
            print("  claims:", *[f"    [{c.id}] {'CRITICAL ' if c.critical else ''}{c.text}"
                                 for c in alt.claims], sep="\n")
            print("  evidence:")
            _evidence(alt.evidence, indent="    ")


def _evidence(evidence, indent: str = "  "):
    for e in evidence:
        print(f"{indent}[{e.claim_id}] {e.result} ({e.tokens} tok, {e.seconds:.0f}s)\n{indent}    {e.proof}")


def main(argv: list[str] | None = None):
    p = argparse.ArgumentParser(prog="spike")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--repo", required=True)
    r.add_argument("hypothesis", nargs="?", help="one line; omit and use --rfc for a file")
    r.add_argument("--rfc", type=Path, help="markdown file with the RFC or plan")
    r.add_argument("--goal", help="what the idea is for; guides the alternative (else inferred)")
    s = sub.add_parser("resume")
    s.add_argument("thread_id")
    a = p.parse_args(argv)

    graph = _graph()
    if notice := tracing_notice():
        print(notice)
    if a.cmd == "run":
        hyp = a.rfc.read_text() if a.rfc else a.hypothesis
        if not hyp:
            sys.exit("give a hypothesis or --rfc FILE")
        tid = str(uuid.uuid4())
        print(f"thread {tid}")
        _drive(graph, run_config(tid, repo=Path(a.repo).expanduser().resolve().name),
               {"hypothesis": hyp, "repo_path": a.repo, **({"goal": a.goal} if a.goal else {})})
    else:
        _drive(graph, run_config(a.thread_id, resumed=True), None)


if __name__ == "__main__":
    main()
