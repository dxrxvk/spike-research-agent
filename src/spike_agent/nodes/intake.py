import subprocess
from pathlib import Path

from ..state import SpikeState


def intake(state: SpikeState) -> dict:
    """Validate the repo and pin the run to its current commit. Plain code, no model."""
    repo = Path(state["repo_path"]).expanduser().resolve()
    if not (repo / ".git").exists():
        raise ValueError(f"{repo} is not a git checkout")
    if not state.get("hypothesis", "").strip():
        raise ValueError("hypothesis is empty")
    sha = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    return {"repo_path": str(repo), "git_sha": sha, "claims": [], "challenges": [], "round": 0}
