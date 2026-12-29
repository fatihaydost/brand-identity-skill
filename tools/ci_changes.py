"""Classify changed files for CI: docs-only changes skip heavy platform runs, anything else fails safe to code=true.

Usage:
    python3 tools/ci_changes.py --event pull_request [--before SHA] [--github-output FILE]
"""
import argparse
import subprocess
import sys

DOCS_FILES = frozenset({
    "README.md",
    "CHANGELOG.md",
    "LICENSE",
    "THIRD_PARTY_NOTICES.md",
    "TRADEMARKS.md",
})
DOCS_PREFIXES = ("docs/", "translations/")
ZERO_SHA = "0" * 40


def is_docs_only(path: str) -> bool:
    norm = path.replace("\\", "/").lstrip("./")
    return norm in DOCS_FILES or norm.startswith(DOCS_PREFIXES)


def needs_code_checks(paths: list[str] | None) -> bool:
    if not paths:
        return True
    return any(not is_docs_only(p) for p in paths)


def _git(args: list[str], cwd: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8")


def _diff_names(base: str, head: str = "HEAD", cwd: str | None = None) -> list[str] | None:
    r = _git(["diff", "--name-only", base, head], cwd=cwd)
    if r.returncode != 0:
        return None
    return [line.strip() for line in r.stdout.splitlines() if line.strip()]


def changed_paths(event: str, before: str = "", cwd: str | None = None) -> list[str] | None:
    if event == "workflow_dispatch":
        return None
    if event == "pull_request":
        if _git(["rev-parse", "--verify", "-q", "HEAD^2"], cwd=cwd).returncode == 0:
            return _diff_names("HEAD^1", "HEAD", cwd=cwd)
        return None
    if event == "push":
        sha = (before or "").strip()
        if sha and sha != ZERO_SHA and _git(["rev-parse", "--verify", "-q", sha], cwd=cwd).returncode == 0:
            return _diff_names(sha, "HEAD", cwd=cwd)
        return None
    return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Classify CI changes into docs-only vs code.")
    ap.add_argument("--event", required=True, help="GitHub Actions event name")
    ap.add_argument("--before", default="", help="Previous commit SHA for push events")
    ap.add_argument("--github-output", default="", help="Path to GITHUB_OUTPUT file")
    args = ap.parse_args(argv)

    paths = changed_paths(args.event, before=args.before)
    code = needs_code_checks(paths)
    value = "true" if code else "false"
    if args.github_output:
        with open(args.github_output, "a", encoding="utf-8") as fh:
            fh.write(f"code={value}\n")
    if paths is None:
        reason = f"fallback ({args.event})"
    elif code:
        code_files = [p for p in paths if not is_docs_only(p)]
        reason = f"{len(code_files)} code/config file(s) changed: {', '.join(code_files[:5])}"
    else:
        reason = f"docs-only ({len(paths)} file(s))"
    print(f"code={value} ({reason})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
