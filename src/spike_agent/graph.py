"""Week 1 graph: read-only. Red team, the loop back to plan_checks and the spike worker
arrive in week 2; dispatch already routes "spike" so that change is additive."""

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from .nodes.approve import approve_plan
from .nodes.extract_claims import extract_claims
from .nodes.intake import intake
from .nodes.map_repo import map_repo
from .nodes.merge import merge_evidence
from .nodes.plan_checks import plan_checks
from .nodes.read_check import read_check
from .nodes.verdict import verdict
from .state import Evidence, SpikeState

WORKERS = {"read": "read_check"}  # week 2: add "spike": "spike"


def safe(worker):
    """One failed worker would fail the whole parallel step, so errors become evidence."""
    def run(payload):
        try:
            return worker(payload)
        except Exception as e:  # noqa: BLE001
            return {"evidence": [Evidence(claim_id=payload["claim"].id, result="unclear",
                                          proof=f"worker error: {type(e).__name__}: {e}")]}
    run.__name__ = worker.__name__
    return run


def dispatch(state: SpikeState):
    pending = [c for c in state["claims"] if c.approved and c.status == "pending"]
    if not pending:
        return "verdict"
    return [Send(WORKERS[c.check], {"claim": c, "repo_path": state["repo_path"],
                                    "repo_map": state.get("repo_map", {})})
            for c in pending]


def build(checkpointer=None, store=None):
    b = StateGraph(SpikeState)
    for name, fn in [("intake", intake), ("map_repo", map_repo),
                     ("extract_claims", extract_claims), ("plan_checks", plan_checks),
                     ("approve_plan", approve_plan), ("read_check", safe(read_check)),
                     ("merge_evidence", merge_evidence), ("verdict", verdict)]:
        b.add_node(name, fn)
    b.add_edge(START, "intake")
    b.add_edge("intake", "map_repo")
    b.add_edge("map_repo", "extract_claims")
    b.add_edge("extract_claims", "plan_checks")
    b.add_edge("plan_checks", "approve_plan")
    b.add_conditional_edges("approve_plan", dispatch, [*WORKERS.values(), "verdict"])
    for w in WORKERS.values():
        b.add_edge(w, "merge_evidence")
    b.add_edge("merge_evidence", "verdict")
    b.add_edge("verdict", END)
    return b.compile(checkpointer=checkpointer, store=store)


# For `langgraph dev`, which supplies its own persistence (day 1 check 3).
graph = build()
