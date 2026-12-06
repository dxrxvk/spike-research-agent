"""A clean checkout of a case's repo at its commit, cached under .bugloc/eval-repos."""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLONES = ROOT / ".bugloc" / "eval-repos"


def _git(*args: str, cwd: Path | None = None) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


def source(repo: str) -> Path | None:
    """A local repo with full history: the path itself, or a cached clone of the URL."""
    if "://" not in repo and not repo.startswith("git@"):
        src = Path(repo).expanduser()
        return src if (src / ".git").exists() else None
    slug = repo.rstrip("/").removesuffix(".git").split("/")[-2:]
    mirror = CLONES / "_src" / "-".join(slug)
    if not mirror.exists():
        mirror.parent.mkdir(parents=True, exist_ok=True)
        _git("clone", "-q", repo, str(mirror))
    return mirror


def checkout(case: dict) -> Path | None:
    """A cached clone of the case's repo at its ref.

    The source repo is never modified. Returns None if a local repo is not on this machine."""
    name = f"{case['id']}-{case['ref']}"
    dest = CLONES / name
    if dest.exists():
        return dest
    src = source(case["repo"])
    if src is None:
        return None
    CLONES.mkdir(parents=True, exist_ok=True)
    tmp = CLONES / f".tmp-{name}"
    subprocess.run(["rm", "-rf", str(tmp)], check=True)
    _git("clone", "-q", "--shared", str(src), str(tmp))
    _git("checkout", "-q", case["ref"], cwd=tmp)
    tmp.rename(dest)  # only a finished checkout gets the cached name
    return dest
