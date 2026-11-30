"""Week 1 graph: read-only. Red team, the loop back to plan_checks and the spike worker
arrive in week 2; dispatch already routes "spike" so that change is additive."""

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from .config import feature
from .nodes.alternative import alternative
from .nodes.approve import approve_plan
from .nodes.collect_docs import collect_docs
from .nodes.extract_claims import extract_claims
from .nodes.ground_claims import ground_claims
from .nodes.index_repo import index_repo
from .nodes.intake import intake
from .nodes.map_repo import map_repo
from .nodes.merge import merge_evidence
from .nodes.plan_checks import plan_checks
from .nodes.read_check import read_check
from .nodes.suggest import suggest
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
    extra = {"docs": state["docs"]} if state.get("docs") else {}
    return [Send(WORKERS[c.check], {"claim": c, "repo_path": state["repo_path"],
                                    "repo_map": state.get("repo_map", {}), **extra})
            for c in pending]


def build(checkpointer=None, store=None):
    """Build the graph. Optional steps join the opening chain when their feature is on;
    with every feature off this is the plain week 1 graph."""
    chain = [("intake", intake)]
    if feature("grounding"):
        chain.append(("index_repo", index_repo))
    chain.append(("map_repo", map_repo))
    if feature("docs"):  # after map_repo: the map's file and model names help pick sections
        chain.append(("collect_docs", collect_docs))
    chain.append(("extract_claims", extract_claims))
    if feature("grounding"):
        chain.append(("ground_claims", ground_claims))
    chain += [("plan_checks", plan_checks), ("approve_plan", approve_plan)]

    tail = [("verdict", verdict)]
    if feature("suggestion"):
        tail.append(("suggest", suggest))
    if feature("alternative"):
        tail.append(("alternative", alternative))

    b = StateGraph(SpikeState)
    for name, fn in [*chain, ("read_check", safe(read_check)),
                     ("merge_evidence", merge_evidence), *tail]:
        b.add_node(name, fn)
    b.add_edge(START, chain[0][0])
    for (a, _), (nxt, _) in zip(chain, chain[1:]):
        b.add_edge(a, nxt)
    b.add_conditional_edges("approve_plan", dispatch, [*WORKERS.values(), "verdict"])
    for w in WORKERS.values():
        b.add_edge(w, "merge_evidence")
    b.add_edge("merge_evidence", "verdict")
    for (a, _), (nxt, _) in zip(tail, tail[1:]):
        b.add_edge(a, nxt)
    b.add_edge(tail[-1][0], END)
    return b.compile(checkpointer=checkpointer, store=store)


# For `langgraph dev`, which supplies its own persistence (day 1 check 3).
graph = build()
