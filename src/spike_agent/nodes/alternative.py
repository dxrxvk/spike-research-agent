"""A third option when the call isn't go (alternative feature).

alternative=propose: one model call names the goal behind the idea and one other idea that
the evidence suggests would reach it, with cited reasons. Shown as untested.
alternative=check: that idea is then checked the same way as the original (claims, plans,
read checks, the same call rule), reusing the repo map, index and docs already built. The
checks are read-only and auto-approved; there is no nested alternative. Its claims and
evidence stay inside the Alternative, apart from the original run's."""

from pydantic import BaseModel, Field

from ..config import feature, model_for
from ..state import Alternative, Claim, Evidence, SpikeState
from .approve import approve_all
from .collect_docs import docs_block
from .extract_claims import extract_claims
from .ground_claims import ground_claims
from .plan_checks import plan_checks
from .read_check import read_check
from .suggest import cited, flags_block
from .verdict import case_lines, make_call

REUSED = ("repo_path", "git_sha", "repo_map", "repo_index", "docs")


class Proposal(BaseModel):
    goal: str = Field(description="What the original idea is for, in one sentence (repeat the stated goal if given)")
    idea: str = Field(description="One different idea that reaches the same goal in this codebase, stated like the original")
    why: list[str] = Field(description="Why it avoids what blocked the original, each citing path:line from the evidence or docs")


SYSTEM = """An idea was checked against a codebase and did not get a go. Propose ONE different
idea that reaches the same goal and that the evidence suggests this codebase can support,
for example by working with a constraint the original idea ran into instead of against it.
State it as a plain idea someone could check, like the original. Give reasons, each citing
at least one path:line from the evidence or the docs below; reasons without one are
discarded. If a goal is given, keep to it; otherwise state the goal you infer."""


def check_idea(state: SpikeState, idea: str) -> tuple[str, list[Claim], list[Evidence]]:
    """Run claims → plans → checks → call for `idea`, reusing what the original run built."""
    from ..graph import safe  # local import: graph imports this module

    inner: dict = {k: state[k] for k in REUSED if k in state} | {"hypothesis": idea}
    inner |= extract_claims(inner)
    if inner.get("repo_index"):
        inner |= ground_claims(inner)
    inner |= plan_checks(inner)
    claims = approve_all(inner["claims"])
    extra = {"docs": inner["docs"]} if inner.get("docs") else {}
    evidence: list[Evidence] = []
    for c in claims:
        evidence += safe(read_check)({"claim": c, "repo_path": inner["repo_path"],
                                      "repo_map": inner.get("repo_map", {}), **extra})["evidence"]
    return make_call(claims, evidence), claims, evidence


def alternative(state: SpikeState) -> dict:
    mode = feature("alternative")
    v = state.get("verdict")
    if not mode or v is None or v.call == "go":
        return {}
    goal = (state.get("goal") or "").strip()
    lines = case_lines(state["hypothesis"], v.call, state["claims"], state.get("evidence", []))
    llm = model_for("alternative").with_structured_output(Proposal, method="json_schema")
    out: Proposal = llm.invoke([
        ("system", SYSTEM),
        ("user", (f"Goal: {goal}\n\n" if goal else "") + "\n".join(lines) + flags_block(v)
                 + docs_block(state.get("docs") or [])),
    ])
    why, dropped = cited(out.why, state["repo_path"])
    alt = Alternative(goal=goal or out.goal, goal_inferred=not goal, idea=out.idea,
                      why=why, dropped=dropped)
    if mode == "check":
        call, claims, evidence = check_idea(state, out.idea)
        alt = alt.model_copy(update={"call": call, "claims": claims, "evidence": evidence})
    return {"alternative": alt}
