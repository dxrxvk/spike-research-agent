"""Check what each claim names against the repo, with plain code (no model).

Adds notes to the claim; never edits its text. A name that is missing can be exactly what
the claim is about ("Booking has an event field"), so that is a fact for the checker to
use, not an error to remove."""

import re
from pathlib import Path

from ..state import Claim, SpikeState
from ..tools import PathEscape, _walk, resolve
from .read_check import _CITE, check_citations

_BACKTICKED = re.compile(r"`([^`\n]{2,80})`")
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_PATH = re.compile(r"[\w.-]+(?:/[\w.-]+)+|[\w-]+\.(?:py|js|ts|vue|json|yaml|yml|toml|md|html|txt|cfg|ini)\b")
MAX_NOTES = 8


def _is_path(text: str) -> bool:
    return bool(_PATH.fullmatch(text))


def _first_use(root: Path, name: str) -> str | None:
    """First whole-word appearance of name in any readable text file, as path:line."""
    word = re.compile(rf"\b{re.escape(name)}\b")
    for p in _walk(root):
        if p.name.startswith(".env") and p.name != ".env.example":
            continue
        try:
            for i, line in enumerate(p.read_text().splitlines(), 1):
                if word.search(line):
                    return f"{p.relative_to(root)}:{i}"
        except (UnicodeDecodeError, OSError):
            continue
    return None


def ground(text: str, index: dict, repo_path: str) -> list[str]:
    root = Path(repo_path).resolve()
    by_name: dict[str, list[dict]] = {}
    for s in index.get("symbols", []):
        by_name.setdefault(s["name"], []).append(s)
    notes: list[str] = []
    named: list[tuple[int, list[dict]]] = []  # (position in text, definitions) per class/function

    def where(h: dict) -> str:
        owner = f" ({h['kind']} of {h['parent']})" if h["parent"] else ""
        return f"{h['path']}:{h['line']}{owner}"

    # 1. paths the claim names
    for path in dict.fromkeys(m.group(0).strip(".") for m in _PATH.finditer(text)):
        try:
            exists = resolve(root, path).exists()
        except PathEscape:
            exists = False
        if not exists:
            notes.append(f"path `{path}` does not exist in the repo")

    # 2. names in backticks: where they are defined, or that they appear nowhere
    seen: set[str] = set()
    for m in _BACKTICKED.finditer(text):
        raw = m.group(1)
        if _is_path(raw.strip()) or (root / raw.strip()).exists():
            continue  # a file name, already covered above
        parts = _IDENT.findall(raw.split("(")[0])
        if not parts or len(parts) > 3:
            continue  # prose or a code snippet, not a name
        name, parent = parts[-1], parts[-2] if len(parts) > 1 else None
        hits = by_name.get(name, [])
        if parent and any(h["parent"] == parent for h in hits):
            hits = [h for h in hits if h["parent"] == parent]
        defs = [h for h in hits if h["kind"] in ("class", "function", "method")]
        if defs:
            named.append((m.start(), defs))
        if raw in seen:
            continue
        seen.add(raw)
        if hits:
            places = ", ".join(where(h) for h in hits[:3])
            more = f" and {len(hits) - 3} more" if len(hits) > 3 else ""
            notes.append(f"`{raw}`: `{name}` is defined at {places}{more}")
        else:
            used = _first_use(root, name)
            notes.append(f"`{raw}`: `{name}` is not defined in the repo's Python code; "
                         + (f"first appears at {used}" if used else "it appears nowhere in the repo"))

    # 3. line ranges the claim cites: does the range hold the thing named just before it?
    _, invalid = check_citations(text, repo_path)
    notes += [f"citation `{c}` points at a file or line that does not exist" for c in invalid]
    for m in _CITE.finditer(text):
        path, start = m.group(1).lstrip("./"), int(m.group(2))
        end = int(m.group(3)) if m.group(3) else start
        before = [defs for pos, defs in named if pos < m.start()]
        if not before:
            continue
        here = [h for h in before[-1] if h["path"] == path]
        if here and not any(start <= h["line"] <= end for h in here):
            notes.append(f"`{here[0]['name']}` is defined at {path}:{here[0]['line']}, "
                         f"outside the cited lines {start}-{end}")
    return list(dict.fromkeys(notes))[:MAX_NOTES]


def ground_claims(state: SpikeState) -> dict:
    index = state.get("repo_index", {})
    claims: list[Claim] = [
        c.model_copy(update={"grounding": ground(c.text, index, state["repo_path"])})
        for c in state["claims"]
    ]
    return {"claims": claims}


def notes_block(claim: Claim) -> str:
    """Text for a prompt: what plain code found about the names in this claim."""
    if not claim.grounding:
        return ""
    return ("\n\nChecked by code search (facts, not opinions):\n"
            + "\n".join(f"- {n}" for n in claim.grounding))
