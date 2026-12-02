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
CHECKPOINT_TYPES = [("spike_agent.state", n) for n in ("Claim", "Evidence", "Challenge", "Verdict")]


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


def _drive(graph, config, inp, approve_all: bool = False) -> dict:
    while True:
        graph.invoke(inp, config)
        snap = graph.get_state(config)
        pending = [i for t in snap.tasks for i in t.interrupts]
        if not pending:
            break
        if approve_all:
            ids = [c["id"] for c in pending[0].value["claims"]]
            print(f"approving all {len(ids)} planned checks: {' '.join(ids)}")
            inp = Command(resume={"approve": "all"})
        else:
            inp = Command(resume=_ask(pending[0].value["claims"]))
    return snap.values


def _print(values: dict):
    v = values.get("verdict")
    if not v:
        print("No verdict.")
        return
    print(f"\nVERDICT: {v.call.upper()}   (repo @ {values['git_sha'][:10]})")
    print("\nReasons:", *[f"  - {r}" for r in v.reasons], sep="\n")
    print("\nGaps:", *[f"  - {g}" for g in v.gaps], sep="\n")
    print(f"\nCheapest next experiment: {v.next_experiment}")
    print("\nEvidence:")
    for e in values.get("evidence", []):
        print(f"  [{e.claim_id}] {e.result} ({e.tokens} tok, {e.seconds:.0f}s)\n      {e.proof}")


def main(argv: list[str] | None = None):
    p = argparse.ArgumentParser(prog="spike")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--repo", required=True)
    r.add_argument("hypothesis", nargs="?", help="one line; omit and use --rfc for a file")
    r.add_argument("--rfc", type=Path, help="markdown file with the RFC or plan")
    r.add_argument("--approve-all", action="store_true",
                   help="approve every planned check without asking (for unattended runs)")
    s = sub.add_parser("resume")
    s.add_argument("thread_id")
    s.add_argument("--approve-all", action="store_true")
    c = sub.add_parser("recheck", help="re-run saved ideas and report verdicts that changed")
    c.add_argument("--repo", required=True)
    c.add_argument("--ideas", type=Path, required=True, help="folder with one .md file per idea")
    c.add_argument("--force", action="store_true", help="run every idea, even if its files are unchanged")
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
        _print(_drive(graph, run_config(tid, repo=Path(a.repo).expanduser().resolve().name),
                      {"hypothesis": hyp, "repo_path": a.repo}, a.approve_all))
    elif a.cmd == "resume":
        _print(_drive(graph, run_config(a.thread_id, resumed=True), None, a.approve_all))
    else:
        from .recheck import recheck

        repo = Path(a.repo).expanduser().resolve()

        def run(text: str, tid: str) -> dict:
            cfg = run_config(tid, name=f"recheck:{tid}", tags=("recheck",), repo=repo.name)
            return _drive(graph, cfg, {"hypothesis": text, "repo_path": str(repo)}, approve_all=True)

        sys.exit(recheck(repo, a.ideas.expanduser().resolve(), a.force, run))


if __name__ == "__main__":
    main()
