#!/usr/bin/env python3
"""Copy the repo to a path with spaces and non-ASCII characters, with a temp and cache folder beside it.

  python tools/hard_path.py --base DIR [--repo DIR] [--github-env FILE]
  python tools/hard_path.py --check

Creates <base>/Çalışma Klasörü/bi (the repo copy, without .git and caches), <base>/Çalışma Klasörü/tmp ş and
<base>/Çalışma Klasörü/cache ğ, then prints BI_HARD_ROOT, TMP, TEMP, TMPDIR and XDG_CACHE_HOME as KEY=VALUE lines
(UTF-8), or appends them to --github-env (CI: "$GITHUB_ENV"). An existing copy is replaced; only the copy is
replaced, the temp and cache folders are kept. --base must not be the repo or inside it (exit 2).

--check prints the current folder, Python's temp folder and XDG_CACHE_HOME one per line and exits 1 unless each
has a space and a non-ASCII character (CI: run from BI_HARD_ROOT right after the copy). Standard library only.
"""
import argparse
import os
import shutil
import sys
import tempfile

HARD_DIR = "Çalışma Klasörü"
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def prepare(base: str, repo: str) -> dict[str, str]:
    hard = os.path.join(os.path.abspath(base), HARD_DIR)
    root = os.path.join(hard, "bi")
    tmp = os.path.join(hard, "tmp ş")
    cache = os.path.join(hard, "cache ğ")
    if os.path.exists(root):
        shutil.rmtree(root)
    shutil.copytree(repo, root, ignore=shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache"))
    os.makedirs(tmp, exist_ok=True)
    os.makedirs(cache, exist_ok=True)
    return {"BI_HARD_ROOT": root, "TMP": tmp, "TEMP": tmp, "TMPDIR": tmp, "XDG_CACHE_HOME": cache}


def not_hard(paths):
    """The paths that lack a space or a non-ASCII character."""
    return [p for p in paths if " " not in p or p.isascii()]


def check() -> int:
    paths = [os.getcwd(), tempfile.gettempdir(), os.environ.get("XDG_CACHE_HOME", "")]
    sys.stdout.buffer.write("".join(p + "\n" for p in paths).encode("utf-8"))
    sys.stdout.flush()
    bad = not_hard(paths)
    if bad:
        print("not on the hard path (no space or no non-ASCII character): " + ", ".join(map(repr, bad)),
              file=sys.stderr)
        return 1
    return 0


def inside(path: str, parent: str) -> bool:
    path, parent = (os.path.normcase(os.path.abspath(p)) for p in (path, parent))
    return path == parent or path.startswith(parent.rstrip(os.sep) + os.sep)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="check that this process runs on the hard path")
    ap.add_argument("--base", help="folder to create the hard path in (required without --check)")
    ap.add_argument("--repo", default=REPO, help="repo to copy (default: this tool's repo)")
    ap.add_argument("--github-env", help="append the variables to this file instead of printing them")
    a = ap.parse_args(argv)
    if a.check:
        return check()
    if not a.base:
        ap.error("--base is required")
    if inside(a.base, a.repo):
        print(f"--base {a.base} is the repo or inside the repo {a.repo}; the copy would nest into itself",
              file=sys.stderr)
        return 2
    text = "".join(f"{k}={v}\n" for k, v in prepare(a.base, a.repo).items())
    if a.github_env:
        with open(a.github_env, "a", encoding="utf-8") as f:
            f.write(text)
    else:
        sys.stdout.buffer.write(text.encode("utf-8"))
        sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
