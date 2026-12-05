"""Mine bug-localisation cases from merged fix PRs: issue text in, files the fix touched out.

A case is kept when the PR closes an issue, the fix touches one or two source files
(tests, docs and changelogs ignored), and the commit before the fix is in the local mirror.
Each case records when the fix merged and whether the issue text names an answer file, so
results can be split by how recent and how easy a case is.
Usage: uv run python -m bugloc_evals.mine   (needs `gh` logged in; reads public repos only)
"""
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / ".spike" / "eval-repos" / "_src"
REPOS = {"pallets/click": ("pallets-click", 5), "encode/httpx": ("encode-httpx", 4),
         "Textualize/rich": ("Textualize-rich", 5), "lark-parser/lark": ("lark-parser-lark", 4),
         "psf/requests": ("psf-requests", 4), "mwaskom/seaborn": ("mwaskom-seaborn", 3),
         "pylint-dev/pylint": ("pylint-dev-pylint", 3),
         "prometheus/client_python": ("prometheus-client_python", 2)}
CLOSES = re.compile(r"(?i)\b(?:fix(?:e[sd])?|close[sd]?|resolve[sd]?)\s*:?\s+#(\d+)")
SKIP = re.compile(r"(^|/)(tests?|docs?|examples?|benchmarks?)/|(^|/)test_|CHANGE|\.md$|\.rst$|\.txt$|\.toml$|\.cfg$|\.ya?ml$")


def gh(path: str):
    out = subprocess.run(["gh", "api", path], capture_output=True, text=True)
    return json.loads(out.stdout) if out.returncode == 0 else None


def git(mirror: Path, *args: str) -> str | None:
    out = subprocess.run(["git", "-C", str(mirror), *args], capture_output=True, text=True)
    return out.stdout.strip() if out.returncode == 0 else None


def mine(repo: str, mirror: Path, want: int) -> list[dict]:
    found, seen = [], set()
    for page in (1, 2, 3):
        res = gh(f"search/issues?q=repo:{repo}+is:pr+is:merged+fix+in:title&sort=created&order=desc&per_page=50&page={page}")
        for item in (res or {}).get("items", []):
            if len(found) == want:
                return found
            m = CLOSES.search(item.get("body") or "")
            if not m:
                continue
            pr = gh(f"repos/{repo}/pulls/{item['number']}")
            issue = gh(f"repos/{repo}/issues/{m.group(1)}")
            if not pr or not issue or "pull_request" in issue or len(issue.get("body") or "") < 150:
                continue
            if issue["number"] in seen:
                continue
            files = gh(f"repos/{repo}/pulls/{item['number']}/files?per_page=100") or []
            gold = [f["filename"] for f in files if f["filename"].endswith(".py") and not SKIP.search(f["filename"])]
            sha = pr.get("merge_commit_sha")
            base = sha and git(mirror, "rev-parse", f"{sha}^1")
            if not (1 <= len(gold) <= 2) or not base:
                continue
            if any(git(mirror, "cat-file", "-e", f"{base}:{g}") is None for g in gold):
                continue  # the fix created the file, so there is nothing to find before it
            seen.add(issue["number"])
            text = f"{issue['title']}\n{issue['body']}"
            found.append({
                "id": f"{repo.split('/')[1]}-{issue['number']}", "repo": f"https://github.com/{repo}.git",
                "ref": base, "issue": issue["number"], "pr": item["number"],
                "merged_at": (pr.get("merged_at") or "")[:10],
                # an easier case: the report itself mentions an answer file by name
                "names_file": any(g.rsplit("/", 1)[-1] in text for g in gold),
                "title": issue["title"], "body": issue["body"][:6000], "gold": gold,
            })
            print(f"  kept {found[-1]['id']}: {issue['title'][:70]} -> {gold}")
    return found


if __name__ == "__main__":
    cases = []
    for repo, (mirror, want) in REPOS.items():
        print(repo)
        cases += mine(repo, SRC / mirror, want)
    (Path(__file__).parent / "cases.json").write_text(json.dumps(cases, indent=1))
    print(f"{len(cases)} cases written")
