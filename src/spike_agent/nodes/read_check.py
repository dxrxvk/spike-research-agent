import json
from typing import Literal

from pydantic import BaseModel, Field

from ..agents import run_read_agent
from ..state import Evidence, WorkerInput


class Finding(BaseModel):
    result: Literal["holds", "fails", "unclear"]
    proof: str = Field(description="path:line references with a short quote of each line, and why they settle the claim")


SYSTEM = """You settle one claim about a codebase by reading code. You cannot run anything.
Answer "holds" or "fails" only when lines you read prove it, and cite every one as
path:line exactly as read_file numbers it. Answer "unclear" when reading can't settle it,
and say what would (a test run, a diff, a live service). Do not guess."""


def read_check(payload: WorkerInput) -> dict:
    claim = payload["claim"]
    task = (f"Claim {claim.id}: {claim.text}\n\nPlan: {claim.plan}\n\n"
            f"Repo map:\n{json.dumps(payload['repo_map'], indent=1)}")
    finding, tokens, seconds = run_read_agent(
        "read_check", payload["repo_path"], SYSTEM, task, Finding, max_tool_calls=15
    )
    return {"evidence": [Evidence(claim_id=claim.id, result=finding.result,
                                  proof=finding.proof, tokens=tokens, seconds=seconds)]}
