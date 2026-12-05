"""The bug localiser. One read-only agent reads the repo and names where the fix belongs.

It reuses the spike agent's harness (`run_read_agent`): three read-only tools scoped to the
repo, a tool-call limit, a structured answer and one retry. The names it answers with are
then checked against the repo in plain code: names that are not files are dropped, and if the
first name is not a file the agent is asked once more.
"""
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, Field

from spike_agent.agents import run_read_agent, with_retry
from spike_agent.tools import resolve

NODE = "locate"       # its model is set per profile in models.yaml
MAX_TOOL_CALLS = 10   # each call resends the conversation, so this bounds tokens and time

SYSTEM = """You locate the source file that must change to fix a reported bug. You can only read code.
Search the repo with the tools, then answer. List up to three files, most likely first, as paths
relative to the repo root exactly as list_dir shows them. Name source files, not tests or docs."""

# Added to the task when the first answer's first name is not a file in the repo.
ASK_AGAIN = ("\n\nYour previous answer named these as files, but they are not files in this repo: {names}. "
             "Search again with the tools and answer with paths relative to the repo root exactly as "
             "list_dir shows them.")


# Any run of leading "./" and "/". A dot that begins a name, and "..", are kept.
LEADING = re.compile(r"^(?:\.?/)+")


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
    return LEADING.sub("", path.strip().strip("`")).split(":")[0]


def split_valid(repo_path: str, names: list[str]) -> tuple[list[str], list[str]]:
    """Split the model's names into (paths that are files in the repo, names that are not)."""
    repo = Path(repo_path).resolve()
    valid, rejected = [], []
    for name in names:
        try:
            p = norm(name)
            ok = bool(p) and resolve(repo, p).is_file()
        except (ValueError, OSError):  # outside the repo, a secrets file, or not a usable path
            ok = False
        if ok:
            valid.append(p)
        else:
            rejected.append(name)
    return valid, rejected


def locate(repo_path: str, issue: str) -> Located:
    """Read the repo and return up to three candidate files, most likely first."""
    task = f"Bug report: {issue}"
    (res, tokens, seconds), attempts = with_retry("locate", lambda: run_read_agent(
        NODE, repo_path, SYSTEM, task, Localisation, max_tool_calls=MAX_TOOL_CALLS))
    valid, rejected = split_valid(repo_path, res.files)
    # Ask again only when the top answer is not a file. An empty list does not ask again.
    if res.files and split_valid(repo_path, res.files[:1])[1]:
        attempts += 1
        note = ASK_AGAIN.format(names=", ".join(repr(n[:80]) for n in rejected))
        try:
            res2, tokens2, seconds2 = run_read_agent(
                NODE, repo_path, SYSTEM, task + note, Localisation, max_tool_calls=MAX_TOOL_CALLS)
        except Exception as e:  # noqa: BLE001 - the first answer still stands if the second ask fails
            print(f"locate second ask failed ({type(e).__name__}: {str(e)[:200]}); keeping the first answer",
                  file=sys.stderr)
        else:
            tokens, seconds = tokens + tokens2, seconds + seconds2
            valid2, _ = split_valid(repo_path, res2.files)
            if valid2:
                res, valid = res2, valid2
    return Located(valid[:3], res.function, res.reasoning, tokens, seconds, attempts)
