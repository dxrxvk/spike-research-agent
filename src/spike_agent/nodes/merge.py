from ..state import Evidence, SpikeState


def consolidate(evidence: list[Evidence]) -> dict[str, str]:
    """One result per claim. Disagreeing results for the same claim become unclear."""
    seen: dict[str, set[str]] = {}
    for e in evidence:
        seen.setdefault(e.claim_id, set()).add(e.result)
    return {cid: rs.pop() if len(rs) == 1 else "unclear" for cid, rs in seen.items()}


def merge_evidence(state: SpikeState) -> dict:
    results = consolidate(state.get("evidence", []))
    claims = [
        c.model_copy(update={"status": "done"}) if c.id in results else c
        for c in state["claims"]
    ]
    return {"claims": claims}
