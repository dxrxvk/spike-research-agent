"""Advice after the verdict (suggestion feature): what blocks the idea and how to do it the
project's way. One model call. Every item must cite a code line or a doc section, and code
drops any that does not. Runs after the call is made and never changes it."""

from pydantic import BaseModel, Field

from ..config import model_for
from ..state import SpikeState, Suggestion
from .collect_docs import docs_block
from .read_check import check_citations
from .verdict import case_lines


class Advice(BaseModel):
    blockers: list[str] = Field(description="What stands in the way, each citing path:line from the evidence")
    approach: list[str] = Field(description="How to do it the way this project does things, each citing path:line in code or docs")
    next_step: str = Field(description="The first concrete step to take")


SYSTEM = """You advise on an idea after it has been checked against a codebase. The call is
already made; do not argue with it. Using only the evidence and the project docs given:
- blockers: what stands in the way of the idea, from the evidence.
- approach: how to build it the way this project already does things (its conventions,
  where logic lives, how it is tested), combining what the docs say with what the code shows.
- next_step: the first concrete thing to do.
Every blocker and approach item must cite at least one path:line that appears in the
evidence or the docs below. Items without a citation are discarded."""


def cited(items: list[str], repo_path: str) -> tuple[list[str], int]:
    """Keep the items that cite at least one real line, in code or docs; count the rest."""
    kept = [i for i in items if check_citations(i, repo_path)[0]]
    return kept, len(items) - len(kept)


def flags_block(verdict) -> str:
    flags = [*verdict.doc_conflicts, *verdict.doc_mismatches] if verdict else []
    return "\n\nFlags:\n" + "\n".join(f"- {f}" for f in flags) if flags else ""


def suggest(state: SpikeState) -> dict:
    v = state.get("verdict")
    if v is None:
        return {}
    lines = case_lines(state["hypothesis"], v.call, state["claims"], state.get("evidence", []))
    llm = model_for("suggest").with_structured_output(Advice, method="json_schema")
    out: Advice = llm.invoke([
        ("system", SYSTEM),
        ("user", "\n".join(lines) + flags_block(v) + docs_block(state.get("docs") or [])),
    ])
    blockers, lost_b = cited(out.blockers, state["repo_path"])
    approach, lost_a = cited(out.approach, state["repo_path"])
    return {"suggestion": Suggestion(blockers=blockers, approach=approach,
                                     next_step=out.next_step, dropped=lost_b + lost_a)}
