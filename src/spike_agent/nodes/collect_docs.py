"""Collect the project's own docs and pick the sections that bear on the idea. No model.

Docs hold what code cannot show: decisions ("no payment provider") and conventions (where
logic lives, how tests run). This step only gathers them, as sections with path:line.
Later steps treat them as statements of intent that may be out of date, never as proof."""

import math
import re
from pathlib import Path

from ..state import SpikeState
from ..tools import _walk

DOC_SUFFIXES = {".md", ".rst"}
SKIP_PARTS = {"tests", "test", "fixtures"}
KEEP_HIDDEN = (".claude", "skills")   # the one dot-folder whose docs are kept
MAX_FILE_BYTES = 300_000
MAX_SECTIONS = 8
MAX_CHARS = 6000          # across all chosen sections
MAX_SECTION_CHARS = 1500

_MD_HEADING = re.compile(r"^#{1,6}\s+(.*\S)\s*$")
_RST_UNDERLINE = re.compile(r"^([=\-~^\"'`#*+])\1{2,}\s*$")
_RULES = re.compile(r"\b(invariants?|rules?|conventions?|decisions?|constraints?|principles?|"
                    r"architecture|design|must|never|always)\b", re.I)
_WORD = re.compile(r"[a-z][a-z0-9_]{2,}")
_STOP = {
    "the", "and", "for", "with", "without", "that", "this", "can", "could", "should", "would",
    "will", "are", "was", "has", "have", "had", "not", "but", "from", "into", "any", "all",
    "one", "two", "its", "it", "our", "use", "used", "using", "new", "add", "added", "adding",
    "need", "needs", "only", "also", "more", "than", "then", "when", "same", "time", "already",
    "code", "change", "changes", "changed", "existing", "being", "them", "there", "which",
}


def _terms(text: str) -> set[str]:
    """Lower-case words with a crude plural strip, so "events" matches "event"."""
    return {w[:-1] if w.endswith("s") and len(w) > 3 else w
            for w in _WORD.findall(text.lower())} - _STOP


def sections(path: str, text: str) -> list[dict]:
    """Split one doc into sections by heading. Each has the heading's path and line."""
    lines = text.splitlines()
    starts: list[tuple[int, str]] = []          # (0-based line of heading, heading text)
    in_fence = False
    for i, line in enumerate(lines):
        if line.lstrip().startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        m = _MD_HEADING.match(line)
        if m:
            starts.append((i, m.group(1).strip("# ").strip()))
        elif (i + 1 < len(lines) and line.strip() and not _RST_UNDERLINE.match(line)
              and _RST_UNDERLINE.match(lines[i + 1])
              and len(lines[i + 1].rstrip()) >= len(line.rstrip())):
            starts.append((i, line.strip()))
    if not starts or starts[0][0] > 0:
        starts.insert(0, (0, ""))               # text before the first heading
    out = []
    for (begin, heading), (end, _) in zip(starts, [*starts[1:], (len(lines), "")]):
        body = lines[begin + (1 if heading else 0):end]
        if body and _RST_UNDERLINE.match(body[0]):
            body = body[1:]
        body_text = "\n".join(body).strip()
        if body_text:
            out.append({"path": path, "line": begin + 1, "heading": heading,
                        "text": body_text[:MAX_SECTION_CHARS]})
    return out


def _hidden(rel: Path) -> bool:
    """Inside a dot-folder (.github, .venv, .claude) — except agent skill files, which
    often state the project's rules."""
    folders = rel.parts[:-1]
    if folders[:2] == KEEP_HIDDEN:
        return False
    return any(part.startswith(".") for part in folders)


def all_sections(repo_path: str) -> list[dict]:
    root = Path(repo_path).resolve()
    out = []
    for p in _walk(root):
        rel = p.relative_to(root)
        if p.suffix.lower() not in DOC_SUFFIXES or SKIP_PARTS & set(rel.parts[:-1]):
            continue
        if _hidden(rel):
            continue
        try:
            if p.stat().st_size > MAX_FILE_BYTES:
                continue
            out += sections(str(rel), p.read_text())
        except (UnicodeDecodeError, OSError):
            continue
    return out


MAP_WEIGHT = 0.5  # a word from the repo map counts half as much as one from the idea
# Words every repo map is full of; they say nothing about which doc section matters.
_GENERIC = {
    "model", "view", "url", "test", "init", "app", "src", "main", "index", "util", "utils",
    "lib", "core", "api", "admin", "config", "migration", "component", "page", "frontend",
    "backend", "server", "client", "service", "route", "router", "handler", "schema",
    "py", "js", "ts", "tsx", "jsx", "vue", "html", "json", "yaml", "yml", "toml", "css",
}
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_LINE = re.compile(r":\d+")


def _code_terms(text: str) -> set[str]:
    """_terms, plus the parts of CamelCase and snake_case names, so a doc that mentions
    `EventSettings` matches "event" as well as "eventsetting"."""
    return _terms(text) | _terms(re.sub(r"_", " ", _CAMEL.sub(" ", text)))


def map_terms(repo_map: dict | None) -> set[str]:
    """Words from the files, models and routes the repo map found: `EventSettings` and
    `tickets/event_settings.py:12` both give "event" and "setting"."""
    if not repo_map:
        return set()
    names = [*repo_map.get("relevant_files", []), *repo_map.get("data_models", []),
             *repo_map.get("routes", [])]
    text = " ".join(re.sub(r"[/._\-]", " ", _CAMEL.sub(" ", _LINE.sub(" ", n))) for n in names)
    return _terms(text) - _GENERIC


def select(found: list[dict], hypothesis: str, repo_map: dict | None = None) -> list[dict]:
    """The sections that share words with the idea, or with what the repo map found, within
    budget.

    A word that is rare across the docs counts for more than one that is everywhere
    ("payment" beats "booking" in a ticketing repo), and rule-like headings get a boost.
    Words from the repo map catch sections that use the code's names instead of the idea's
    ("second event" vs `EventSettings`); they count at MAP_WEIGHT so the idea still leads."""
    want = _terms(hypothesis)
    extra = map_terms(repo_map) - want
    words = [_code_terms(f"{s['heading']} {s['text']}") for s in found]
    seen_in = {t: sum(t in w for w in words) for t in want | extra}
    scored = []
    for s, w in zip(found, words):
        score = (sum(math.log(1 + len(found) / seen_in[t]) for t in want & w)
                 + MAP_WEIGHT * sum(math.log(1 + len(found) / seen_in[t]) for t in extra & w))
        if score:
            if _RULES.search(s["heading"]):
                score *= 1.25
            scored.append((-score, s["path"], s["line"], s))
    chosen, used = [], 0
    for *_, s in sorted(scored, key=lambda t: t[:3]):
        if len(chosen) == MAX_SECTIONS or used + len(s["text"]) > MAX_CHARS:
            continue
        chosen.append(s)
        used += len(s["text"])
    return chosen


def collect_docs(state: SpikeState) -> dict:
    return {"docs": select(all_sections(state["repo_path"]), state["hypothesis"],
                           state.get("repo_map"))}


def ref(section: dict) -> str:
    return f"{section['path']}:{section['line']}"


def docs_block(docs: list[dict], title: str = "Project docs") -> str:
    """Doc sections for a prompt, each headed by its path:line so it can be cited."""
    if not docs:
        return ""
    parts = [f"[{ref(d)}] {d['heading']}\n{d['text'].strip()}" for d in docs]
    return (f"\n\n{title} (statements of intent that may be out of date; the code settles "
            "any disagreement):\n\n" + "\n\n".join(parts))
