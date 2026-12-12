"""Read-only repo tools, confined to one checkout. There are no write or exec tools."""

import re
from pathlib import Path

from langchain_core.tools import BaseTool, tool

SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", ".mypy_cache"}
MAX_READ_LINES = 400
MAX_GREP_HITS = 60


class PathEscape(ValueError):
    pass


def resolve(repo: Path, rel: str) -> Path:
    """Resolve rel inside repo, refusing anything outside it or any secrets file."""
    target = (repo / rel).resolve()
    if target != repo and repo not in target.parents:
        raise PathEscape(f"{rel} is outside the repo")
    if target.name.startswith(".env") and target.name != ".env.example":
        raise PathEscape(f"{rel} may hold secrets and is not readable")
    return target


def _walk(root: Path):
    for p in sorted(root.rglob("*")):
        if any(part in SKIP_DIRS for part in p.relative_to(root).parts):
            continue
        if p.is_file():
            yield p


def make_tools(repo_path: str) -> list[BaseTool]:
    repo = Path(repo_path).resolve()

    @tool
    def list_dir(path: str = ".") -> str:
        """List files and folders directly under a repo-relative path."""
        try:
            d = resolve(repo, path)
        except PathEscape as e:
            return f"error: {e}"
        if not d.is_dir():
            return f"error: {path} is not a directory"
        rows = [
            f"{c.name}/" if c.is_dir() else c.name
            for c in sorted(d.iterdir())
            if c.name not in SKIP_DIRS
        ]
        return "\n".join(rows) or "(empty)"

    @tool
    def read_file(path: str, start: int = 1, end: int | None = None) -> str:
        """Read a repo-relative file with line numbers. Cite evidence as path:line."""
        try:
            f = resolve(repo, path)
        except PathEscape as e:
            return f"error: {e}"
        if not f.is_file():
            return f"error: {path} is not a file"
        try:
            lines = f.read_text(errors="replace").splitlines()
        except OSError as e:
            return f"error: {e}"
        start = max(start, 1)
        if start > len(lines) and start > 1:
            n = len(lines)
            return f"error: {path} has {n} line{'' if n == 1 else 's'}, so there is no line {start}"
        end = min(end or start + MAX_READ_LINES - 1, start + MAX_READ_LINES - 1, len(lines))
        body = "\n".join(f"{i}: {lines[i - 1]}" for i in range(start, end + 1))
        more = f"\n... {len(lines) - end} more lines" if end < len(lines) else ""
        return body + more

    @tool
    def grep(pattern: str, path: str = ".", glob: str = "*") -> str:
        """Search file contents with a Python regex. Returns path:line: text matches."""
        try:
            root = resolve(repo, path)
            rx = re.compile(pattern)
        except (PathEscape, re.error) as e:
            return f"error: {e}"
        hits = []
        files = [root] if root.is_file() else _walk(root)
        for f in files:
            if not f.match(glob) or f.name.startswith(".env"):
                continue
            try:
                # A link met in the walk may lead outside the repo or to a secrets file.
                resolve(repo, str(f.relative_to(repo)))
            except PathEscape:
                continue
            try:
                text = f.read_text(errors="strict")
            except (UnicodeDecodeError, OSError):
                continue
            for n, line in enumerate(text.splitlines(), 1):
                if rx.search(line):
                    hits.append(f"{f.relative_to(repo)}:{n}: {line.strip()[:200]}")
                    if len(hits) >= MAX_GREP_HITS:
                        return "\n".join(hits) + "\n... more hits, narrow the pattern"
        return "\n".join(hits) or "no matches"

    return [list_dir, read_file, grep]
