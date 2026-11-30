import sys
from pathlib import Path

from pydantic import BaseModel, Field

from ..agents import run_read_agent
from ..state import SpikeState
from ..tools import PathEscape, resolve


class RepoMap(BaseModel):
    stack: str = Field(description="Languages and frameworks, one line, from the dependency files")
    relevant_files: list[str] = Field(description="Repo-relative paths the idea touches")
    data_models: list[str] = Field(description="Models or tables involved, as path:line Name")
    routes: list[str] = Field(description="Existing routes or endpoints involved, as path:line")
    test_command: str = Field(description="How the repo runs its tests, from Makefile/README/CI")
    notes: str = Field(description="Anything else a checker needs to know, briefly")


SYSTEM = """You map a codebase so other agents can test an idea against it.
Use the tools to find what the idea touches: files, data models, routes and the test
command. Read only what you need.

Report only what the tools showed you. Copy paths exactly as the tools print them; never
guess a path. Give every data model and route as path:line, taken from a file you read.
Take the stack from the dependency files (pyproject.toml, package.json and so on) and the
test command from the Makefile, README or CI config."""


def drop_missing(repo_map: dict, repo_path: str) -> dict:
    """Remove paths the model listed that do not exist, and say so in the notes."""
    root = Path(repo_path).resolve()
    kept, dropped = [], []
    for rel in repo_map["relevant_files"]:
        try:
            exists = resolve(root, rel.split(":")[0]).exists()
        except PathEscape:
            exists = False
        (kept if exists else dropped).append(rel)
    if dropped:
        repo_map["notes"] = (f"{repo_map['notes']} (Dropped paths that do not exist: "
                             f"{', '.join(dropped)}.)").strip()
    repo_map["relevant_files"] = kept
    return repo_map


ATTEMPTS = 2  # local models sometimes send a malformed tool call or no result; one retry clears most


def map_repo(state: SpikeState) -> dict:
    task = f"Idea to test:\n{state['hypothesis']}\n\nMap the parts of this repo it touches."
    for attempt in range(1, ATTEMPTS + 1):
        try:
            result, _, _ = run_read_agent(
                "map_repo", state["repo_path"], SYSTEM, task, RepoMap, max_tool_calls=30
            )
            break
        except Exception as e:  # noqa: BLE001 - any failure here would end the whole run
            if attempt == ATTEMPTS:
                raise
            print(f"map_repo attempt {attempt} failed ({type(e).__name__}: {str(e)[:200]}); retrying",
                  file=sys.stderr)
    return {"repo_map": drop_missing(result.model_dump(), state["repo_path"]),
            "map_attempts": attempt}
