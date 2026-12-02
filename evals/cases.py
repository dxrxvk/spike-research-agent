"""Load eval cases and prepare a clean checkout for each one."""

import subprocess
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CLONES = ROOT / ".spike" / "eval-repos"
PATCHES = HERE / "patches"

# Fixed selections of case or pair ids, so repeated short runs compare like with like.
# quick: one pair from each public source plus four ticketing cases (6 go, 5 no-go,
# 1 needs-first). About 2.5 hours on a local model, against 9 for the full set.
SUBSETS = {
    "quick": [
        "click-hide-progress", "httpx-zstd", "fea-lark-find-token", "nocode-requests-json-error",
        "ticketing-two-events", "ticketing-venue-csv", "ticketing-surname-sort",
        "ticketing-h-seat-traffic-light",
    ],
    # mini: 3 go, 3 no-go, about 40 minutes on a local model. Each case is worth 17 points,
    # so it shows whether a change broke something, not small differences.
    "mini": ["httpx-zstd", "fea-lark-find-token", "ticketing-venue-csv", "ticketing-two-events"],
}


def select(cases: list[dict], ids: list[str]) -> list[dict]:
    """Cases whose id or pair name is in `ids`. An id that matches nothing is an error."""
    known = {c["id"] for c in cases} | {c["pair"] for c in cases if c.get("pair")}
    if missing := [i for i in ids if i not in known]:
        raise ValueError(f"No such case or pair: {', '.join(missing)}")
    return [c for c in cases if c["id"] in ids or c.get("pair") in ids]


def load_cases() -> list[dict]:
    """Read cases.yaml. A `pair` entry becomes two cases: one per side."""
    out = []
    for entry in yaml.safe_load((HERE / "cases.yaml").read_text()):
        if "pair" not in entry:
            out.append({"source": "handwritten", **entry})
            continue
        base = {k: entry[k] for k in ("repo", "hypothesis") if k in entry}
        base["source"] = entry.get("source", "paired")
        for side, call in (("absent_at", "no-go"), ("present_at", "go")):
            spec = entry[side]
            out.append({
                **base,
                "id": f"{entry['pair']}@{'present' if side == 'present_at' else 'absent'}",
                "pair": entry["pair"],
                "ref": str(spec["ref"]),
                "patch": spec.get("patch"),
                "expected_call": call,
                # evidence should cite the anchors when present; they must not exist when absent
                "anchors": entry["anchors"] if side == "present_at" else [],
                "absent": entry["anchors"] if side == "absent_at" else [],
            })
    return out


def _git(*args: str, cwd: Path | None = None) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


def _source(repo: str) -> Path | None:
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
    """A cached clone of the case's repo at its ref, with its patch applied and committed.

    The source repo is never modified. Returns None if a local repo is not on this machine."""
    name = case["id"] if case.get("pair") else f"{case['id']}-{case['ref']}"
    dest = CLONES / name
    if dest.exists():
        return dest
    src = _source(case["repo"])
    if src is None:
        return None
    CLONES.mkdir(parents=True, exist_ok=True)
    tmp = CLONES / f".tmp-{name}"
    subprocess.run(["rm", "-rf", str(tmp)], check=True)
    _git("clone", "-q", "--shared", str(src), str(tmp))
    _git("checkout", "-q", case["ref"], cwd=tmp)
    if case.get("patch"):
        _git("apply", "--whitespace=nowarn", str(PATCHES / case["patch"]), cwd=tmp)
        _git("add", "-A", cwd=tmp)
        _git("-c", "user.name=evals", "-c", "user.email=evals@local", "commit", "-q",
             "-m", f"evals: apply {case['patch']}", cwd=tmp)
    tmp.rename(dest)  # only a finished checkout gets the cached name
    return dest
