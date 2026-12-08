"""bugloc run --repo PATH --issue FILE: print where a reported bug most likely needs fixing."""
import argparse
import os
import sys
from pathlib import Path


def main() -> int:
    p = argparse.ArgumentParser(prog="bugloc")
    sub = p.add_subparsers(dest="cmd", required=True)
    run = sub.add_parser("run", help="locate the file to change for one bug report")
    run.add_argument("--repo", required=True, type=Path, help="path to a local checkout")
    run.add_argument("--issue", required=True, type=Path, help="text file holding the bug report")
    run.add_argument("--profile", help="models.yaml profile (default: its `profile:` line)")
    a = p.parse_args()
    if a.profile:
        os.environ["BUGLOC_PROFILE"] = a.profile
    if not a.repo.is_dir():
        raise SystemExit(f"{a.repo} is not a directory")
    # No is_file() check, so piped input such as /dev/stdin is still read.
    if not a.issue.exists():
        raise SystemExit(f"{a.issue} does not exist")
    if a.issue.is_dir():
        raise SystemExit(f"{a.issue} is a directory, not a file")
    try:
        issue = a.issue.read_text()
    except (OSError, UnicodeDecodeError) as e:
        raise SystemExit(f"{a.issue} cannot be read: {e}")
    if not issue.strip():
        raise SystemExit(f"{a.issue} is empty")

    from .agent import locate

    found = locate(str(a.repo.resolve()), issue)
    if not found.files:
        print("No file named.", file=sys.stderr)
        return 1
    for i, f in enumerate(found.files, 1):
        print(f"{i}. {f}")
    print(f"\nChange: {found.function}\n\n{found.reasoning}\n\n({found.tokens} tokens, {found.seconds:.0f}s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
