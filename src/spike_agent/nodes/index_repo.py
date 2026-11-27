"""Symbol index of the repo, built with plain code (no model).

Lists every Python class, function, method and class-level field with its path and line,
so later steps can check what a claim names instead of trusting a model's memory.
Only Python is indexed; `build_index` records how many other source files it skipped, so
nobody reads "not in the index" as "not in the repo" for those languages."""

import ast
import json
from pathlib import Path

from ..config import ROOT
from ..state import SpikeState
from ..tools import _walk

CACHE = ROOT / ".spike" / "maps"
OTHER_SOURCE = {".js", ".ts", ".jsx", ".tsx", ".vue", ".go", ".rb", ".java", ".rs", ".php"}


def _symbols(path: str, tree: ast.AST) -> list[dict]:
    out = []

    def add(name, kind, line, parent):
        out.append({"name": name, "kind": kind, "path": path, "line": line, "parent": parent})

    def visit(node, parent):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                add(child.name, "class", child.lineno, parent)
                visit(child, child.name)
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                add(child.name, "method" if parent else "function", child.lineno, parent)
            elif isinstance(child, (ast.Assign, ast.AnnAssign)) and isinstance(node, (ast.ClassDef, ast.Module)):
                targets = child.targets if isinstance(child, ast.Assign) else [child.target]
                for t in targets:
                    if isinstance(t, ast.Name):
                        add(t.id, "field" if parent else "constant", child.lineno, parent)

    visit(tree, None)
    return out


def build_index(repo_path: str) -> dict:
    root = Path(repo_path).resolve()
    symbols, indexed, unparsed, other = [], 0, [], 0
    for p in _walk(root):
        rel = str(p.relative_to(root))
        if p.suffix == ".py":
            try:
                symbols += _symbols(rel, ast.parse(p.read_text(errors="replace")))
                indexed += 1
            except SyntaxError:
                unparsed.append(rel)
        elif p.suffix in OTHER_SOURCE:
            other += 1
    return {"languages": ["python"], "python_files": indexed, "unparsed": unparsed,
            "other_source_files": other, "symbols": symbols}


def index_repo(state: SpikeState) -> dict:
    """Build the index once per commit; a second idea on the same commit reuses it."""
    cached = CACHE / f"{state['git_sha']}.json"
    if cached.exists():
        return {"repo_index": json.loads(cached.read_text())}
    index = build_index(state["repo_path"])
    CACHE.mkdir(parents=True, exist_ok=True)
    cached.write_text(json.dumps(index))
    return {"repo_index": index}
