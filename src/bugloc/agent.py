"""The bug localiser. One read-only agent reads the repo and names where the fix belongs.

It reuses the spike agent's harness (`run_read_agent`): three read-only tools scoped to the
repo, a tool-call limit, a structured answer and one retry.
"""
from dataclasses import dataclass

from pydantic import BaseModel, Field

from spike_agent.agents import run_read_agent, with_retry

NODE = "locate"       # its model is set per profile in models.yaml
MAX_TOOL_CALLS = 10   # each call resends the conversation, so this bounds tokens and time

SYSTEM = """You locate the source file that must change to fix a reported bug. You can only read code.
Search the repo with the tools, then answer. List up to three files, most likely first, as paths
relative to the repo root exactly as list_dir shows them. Name source files, not tests or docs."""


class Localisation(BaseModel):
    reasoning: str = Field(description="What you read and why it points at these files, with path:line references")
    files: list[str] = Field(description="Up to three repo-relative paths, most likely first")
    function: str = Field(description="The function, method or class in the first file that needs the change")


@dataclass
class Located:
    files: list[str]
    function: str
    reasoning: str
    tokens: int
    seconds: float
    attempts: int


def norm(path: str) -> str:
    """A path as the model wrote it, reduced to a repo-relative path."""
    return path.strip().strip("`").lstrip("./").split(":")[0]


def locate(repo_path: str, issue: str) -> Located:
    """Read the repo and return up to three candidate files, most likely first."""
    (res, tokens, seconds), attempts = with_retry("locate", lambda: run_read_agent(
        NODE, repo_path, SYSTEM, f"Bug report: {issue}", Localisation, max_tool_calls=MAX_TOOL_CALLS))
    return Located([norm(f) for f in res.files][:3], res.function, res.reasoning, tokens, seconds, attempts)
