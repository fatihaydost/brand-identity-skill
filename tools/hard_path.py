#!/usr/bin/env python3
"""Copy the repo to a path with spaces and non-ASCII characters, with a temp and cache folder beside it.

  python tools/hard_path.py --base DIR [--repo DIR] [--github-env FILE]

Creates <base>/Çalışma Klasörü/bi (the repo copy, without .git and caches), <base>/Çalışma Klasörü/tmp ş and
<base>/Çalışma Klasörü/cache ğ, then prints BI_HARD_ROOT, TMP, TEMP, TMPDIR and XDG_CACHE_HOME as KEY=VALUE lines
(UTF-8), or appends them to --github-env (CI: "$GITHUB_ENV"). An existing copy is replaced. Standard library only.
"""
import argparse
import os
import shutil
import sys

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


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base", required=True, help="folder to create the hard path in")
    ap.add_argument("--repo", default=REPO, help="repo to copy (default: this tool's repo)")
    ap.add_argument("--github-env", help="append the variables to this file instead of printing them")
    a = ap.parse_args(argv)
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
