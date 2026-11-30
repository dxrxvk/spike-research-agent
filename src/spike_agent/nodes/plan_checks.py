import json
from typing import Literal

from pydantic import BaseModel, Field

from ..agents import with_retry
from ..config import model_for
from ..state import SpikeState
from .ground_claims import notes_block

# Week 1 is read-only: the planner may say a claim needs a spike, but it is checked by
# reading and the worker reports what reading could not settle. Flip in week 2.
SPIKES_ENABLED = False


class CheckPlan(BaseModel):
    claim_id: str
    check: Literal["read", "spike"]
    plan: str = Field(description="Exact files to open and what to look for, or the spike to write and the command to run")


class CheckPlans(BaseModel):
    plans: list[CheckPlan]


SYSTEM = """You plan how to settle each claim against a codebase.
Choose "read" when reading code can settle the claim. Choose "spike" only when it cannot,
for example when the claim is about whether tests still pass after a change. Spikes are
expensive. Write a concrete plan: which files, which symbols, what would prove or
disprove the claim."""


def plan_checks(state: SpikeState) -> dict:
    pending = [c for c in state["claims"] if c.status == "pending" and not c.plan]
    if not pending:
        return {}
    llm = model_for("plan_checks").with_structured_output(CheckPlans, method="json_schema")
    def call() -> CheckPlans:
        out = llm.invoke([
            ("system", SYSTEM),
            ("user", "Claims:\n" + "\n".join(f"{c.id}: {c.text}{notes_block(c)}" for c in pending)
                     + f"\n\nRepo map:\n{json.dumps(state['repo_map'], indent=1)}"),
        ])
        if out is None:
            raise ValueError("plan_checks: model did not return valid plans")
        return out

    out, _ = with_retry("plan_checks", call)
    by_id = {p.claim_id: p for p in out.plans}
    claims = []
    for c in state["claims"]:
        p = by_id.get(c.id)
        if p and c in pending:
            plan = p.plan
            if p.check == "spike" and not SPIKES_ENABLED:
                plan += "\n(Planner wanted a spike; read-only run, so report what reading can't settle.)"
            c = c.model_copy(update={"check": p.check if SPIKES_ENABLED else "read", "plan": plan})
        claims.append(c)
    return {"claims": claims}
