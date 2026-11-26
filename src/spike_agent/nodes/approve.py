"""Human approval. Every check is shown before anything runs; approval is per run."""

from langgraph.types import interrupt

from ..state import Claim, SpikeState


def approve_all(claims: list[Claim]) -> list[Claim]:
    return [c.model_copy(update={"approved": True}) if c.status == "pending" else c for c in claims]


def apply_decision(claims: list[Claim], decision: dict) -> list[Claim]:
    """decision: {"approve": ["c1"] | "all", "drop": ["c2"], "edit": {"c3": {"plan": ...}}}.

    Dropped claims are removed. Pending claims not approved stay unapproved and unchecked.
    """
    if decision.get("approve") == "all":
        claims = approve_all(claims)
    drop = set(decision.get("drop", []))
    approve = set(decision.get("approve", [])) if decision.get("approve") != "all" else set()
    edits = decision.get("edit", {})
    out = []
    for c in claims:
        if c.id in drop:
            continue
        if c.id in edits:
            allowed = {k: v for k, v in edits[c.id].items() if k in {"plan", "check", "text", "critical"}}
            c = c.model_copy(update=allowed)
        if c.id in approve:
            c = c.model_copy(update={"approved": True})
        out.append(c)
    return out


def approve_plan(state: SpikeState) -> dict:
    pending = [c for c in state["claims"] if c.status == "pending"]
    if state.get("round", 0) > 0 and all(c.check == "read" for c in pending):
        return {"claims": approve_all(state["claims"])}
    decision = interrupt({"claims": [c.model_dump() for c in pending]})
    return {"claims": apply_decision(state["claims"], decision)}
