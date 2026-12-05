"""Mine bug-localisation cases from merged fix PRs: issue text in, files the fix touched out.

    uv run python -m bugloc_evals.mine --out bugloc_evals/pool.json --per-repo 20 --skip-named

A case is kept when the PR closes an issue with real text, the fix touches one to three
source files (tests, docs and changelogs ignored), those files existed before the fix, and
the commit before the fix is in the local mirror. Each case records when the fix merged and
whether the issue text names an answer file, so results can be split by how recent and how
easy a case is. Needs `gh` logged in; reads public repos only.
"""
import argparse
import json
import re
import subprocess
import time
from pathlib import Path

from evals.cases import _source

REPOS = ["pallets/click", "encode/httpx", "Textualize/rich", "lark-parser/lark", "psf/requests",
         "mwaskom/seaborn", "pylint-dev/pylint", "prometheus/client_python",
         "pytest-dev/pytest", "pallets/flask", "pydantic/pydantic", "sphinx-doc/sphinx"]
CLOSES = re.compile(r"(?i)\b(?:fix(?:e[sd])?|close[sd]?|resolve[sd]?)\s*:?\s+#(\d+)")
SKIP = re.compile(r"(^|/)(tests?|testing|docs?|examples?|benchmarks?)/|(^|/)test_|_test\.py$|CHANGE|(^|/)(AUTHORS|LICENSE)|"
                  r"\.md$|\.rst$|\.txt$|\.toml$|\.cfg$|\.ya?ml$")


def gh(path: str):
    out = subprocess.run(["gh", "api", path], capture_output=True, text=True)
    return json.loads(out.stdout) if out.returncode == 0 else None


def git(mirror: Path, *args: str) -> str | None:
    out = subprocess.run(["git", "-C", str(mirror), *args], capture_output=True, text=True)
    return out.stdout.strip() if out.returncode == 0 else None


def named(text: str, gold: list[str]) -> bool:
    """The report mentions an answer file by its file name."""
    return any(g.rsplit("/", 1)[-1] in text for g in gold)


def mine(repo: str, want: int, max_files: int, skip_named: bool, skip_ids: set[str]) -> list[dict]:
    mirror = _source(f"https://github.com/{repo}.git")
    found, seen = [], set()
    for page in range(1, 6):
        query = f"search/issues?q=repo:{repo}+is:pr+is:merged+fix+in:title&sort=created&order=desc&per_page=50&page={page}"
        res = gh(query)
        if res is None:  # the search API allows 30 calls a minute; wait and try once more
            time.sleep(45)
            res = gh(query)
        items = (res or {}).get("items", [])
        if not items:
            break
        for item in items:
            if len(found) == want:
                return found
            m = CLOSES.search(item.get("body") or "")
            if not m or m.group(1) in seen:
                continue
            case_id = f"{repo.split('/')[1]}-{m.group(1)}"
            if case_id in skip_ids:
                continue
            issue = gh(f"repos/{repo}/issues/{m.group(1)}")
            if not issue or "pull_request" in issue or len(issue.get("body") or "") < 150:
                continue
            files = gh(f"repos/{repo}/pulls/{item['number']}/files?per_page=100") or []
            source = [f["filename"] for f in files if not SKIP.search(f["filename"])]
            if any(not f.endswith(".py") for f in source):
                continue  # the fix also changed non-Python source, so a .py answer key would be incomplete
            gold = source
            text = f"{issue['title']}\n{issue['body']}"
            if not (1 <= len(gold) <= max_files) or (skip_named and named(text, gold)):
                continue
            pr = gh(f"repos/{repo}/pulls/{item['number']}")
            sha = pr and pr.get("merge_commit_sha")
            base = sha and git(mirror, "rev-parse", f"{sha}^1")
            if not base or any(git(mirror, "cat-file", "-e", f"{base}:{g}") is None for g in gold):
                continue  # not in the mirror, or the fix created the file so there was nothing to find
            seen.add(m.group(1))
            found.append({
                "id": case_id, "repo": f"https://github.com/{repo}.git",
                "ref": base, "issue": issue["number"], "pr": item["number"],
                "merged_at": (pr.get("merged_at") or "")[:10], "names_file": named(text, gold),
                "title": issue["title"], "body": issue["body"][:6000], "gold": gold,
            })
            print(f"  kept {case_id}: {issue['title'][:70]} -> {gold}", flush=True)
    return found


def main() -> None:
    p = argparse.ArgumentParser(prog="bugloc_evals.mine")
    p.add_argument("--out", required=True, type=Path, help="file to write; never defaults to cases.json")
    p.add_argument("--per-repo", type=int, default=5)
    p.add_argument("--max-files", type=int, default=3, help="most source files a fix may touch")
    p.add_argument("--skip-named", action="store_true", help="drop cases whose issue names an answer file")
    p.add_argument("--skip-cases", type=Path, help="a cases file whose ids are left out")
    p.add_argument("--repo", action="append", help="owner/name; repeatable (default: the built-in list)")
    a = p.parse_args()
    skip = {c["id"] for c in json.loads(a.skip_cases.read_text())} if a.skip_cases else set()
    cases = []
    for repo in a.repo or REPOS:
        print(repo, flush=True)
        cases += mine(repo, a.per_repo, a.max_files, a.skip_named, skip)
    a.out.write_text(json.dumps(cases, indent=1))
    print(f"{len(cases)} cases written to {a.out}")


if __name__ == "__main__":
    main()
