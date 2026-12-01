#!/usr/bin/env python3
"""Run the skill end to end the way a user does: init, draft, logos, build, kit, site extract.

  python tools/e2e_user_flow.py [--runner uv|python] [--requirements FILE] [--work DIR]
                                [--known-issue STEP=REASON]... [--json FILE]

Each step runs `brand.py` in a fresh interpreter (`uv run --no-project --with-requirements FILE python`, or this
Python with --runner python) and is ok when it exits 0 and wrote its expected files. The draft uses the fixture
fonts (no downloads); site extract reads tests/site/fixtures/cafe.html from a local HTTP server.
A failing step named by --known-issue is reported as KNOWN and does not fail the run. Exit 0 when every step is ok
or known, 1 otherwise.
"""
import argparse
import functools
import http.server
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BRAND = os.path.join(ROOT, "skills", "brand-identity", "scripts", "brand.py")
SITE_FIXTURES = os.path.join(ROOT, "tests", "site", "fixtures")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

sys.path.insert(0, os.path.join(ROOT, "skills", "brand-identity", "scripts"))

import bench_build  # noqa: E402
import render_png  # noqa: E402

STEPS = ("init", "draft", "logos", "build", "kit", "site-extract")
NAME = "E2E Flow"
SLUG = "e2e-flow"
# Files each step must leave, relative to the brand work folder.
EXPECTED = {
    "init": ["brief.json", "sets.json"],
    "draft": ["sets.json"],
    "logos": ["logo-sheet.png"],
    "build": ["board.png", "review.png", "table.md", "sets/A/identity.json"],
    "kit": [f"kit/A/{SLUG}-guidelines.pdf", "kit/A/tokens/tokens.css"],
    "site-extract": ["site/extract.json"],
}


def verdict(results, known):
    """(exit code, report lines) over step results; a failing step in `known` is reported, not failed."""
    code, lines = 0, []
    for r in results:
        step = r["step"]
        if r["exit"] == 0 and not r["missing"]:
            lines.append(f"ok {step} ({r['seconds']} s)")
        elif step in known:
            lines.append(f"KNOWN {step}: {known[step]}")
        else:
            lines.append(f"FAIL {step}")
            code = 1
    return code, lines


def _command(runner, requirements):
    if runner == "uv":
        return ["uv", "run", "--no-project", "--with-requirements", requirements, "python", BRAND]
    return [sys.executable, BRAND]


def browser_version(browser):
    """Name and version of the browser at `browser`, or None.

    Windows Chrome/Edge print nothing for --version (GUI binaries), so there it is the executable's file version.
    """
    if not browser:
        return None
    if os.name == "nt":
        path = browser.replace("'", "''")
        script = (f"$v = (Get-Item -LiteralPath '{path}').VersionInfo; "
                  '"$($v.ProductName) $($v.ProductVersion)"')
        cmd = ["powershell", "-NoProfile", "-NonInteractive", "-Command", script]
    else:
        cmd = [browser, "--version"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    return r.stdout.strip() or None


def _missing(work, step):
    return [p for p in EXPECTED[step] if not os.path.isfile(os.path.join(work, p))]


class _Server:
    """tests/site/fixtures over HTTP on 127.0.0.1 and a free port."""

    def __enter__(self):
        handler = functools.partial(_QuietHandler, directory=SITE_FIXTURES)
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return self.httpd.server_address[1]

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def flow(cmd, base):
    """Run the six steps under `base`; returns one result per step."""
    work = os.path.join(base, "brand-identity", SLUG)
    results = []

    def step(name, fn):
        t0 = time.perf_counter()
        try:
            code = fn()
        except Exception as e:  # a step that cannot even start is a failed step, not a crashed check
            print(f"{name}: {type(e).__name__}: {e}", file=sys.stderr)
            code = 1
        results.append({"step": name, "exit": code, "seconds": round(time.perf_counter() - t0, 2),
                        "missing": _missing(work, name)})

    def run(*args, cwd=None):
        r = subprocess.run([*cmd, *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                           errors="replace")
        if r.returncode != 0:
            sys.stderr.write(f"$ brand.py {' '.join(args)} -> exit {r.returncode}\n{r.stdout}{r.stderr}\n")
        return r.returncode

    def draft():
        with open(os.path.join(work, "sets.json"), "w", encoding="utf-8") as fh:
            json.dump(bench_build.offline_draft(2), fh)
        return 0

    def site_extract():
        with _Server() as port:
            return run("site", "extract", f"http://127.0.0.1:{port}/cafe.html", work)

    step("init", lambda: run("init", NAME, "--sets", "2", "--langs", "en", "--numbers", cwd=base))
    step("draft", draft)
    step("logos", lambda: run("logos", work))
    step("build", lambda: run("build", work))
    step("kit", lambda: run("kit", os.path.join(work, "sets", "A")))
    step("site-extract", site_extract)
    return results


def _known(pairs, ap):
    known = {}
    for pair in pairs:
        step, sep, reason = pair.partition("=")
        if not sep or step not in STEPS:
            ap.error(f"--known-issue wants STEP=REASON with STEP one of {', '.join(STEPS)}: {pair!r}")
        known[step] = reason
    return known


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--runner", choices=["uv", "python"], default="uv")
    ap.add_argument("--requirements", default="requirements.txt", metavar="FILE",
                    help="requirements file for --runner uv (default: requirements.txt)")
    ap.add_argument("--work", metavar="DIR", help="run here and keep the files (default: a temporary folder)")
    ap.add_argument("--known-issue", action="append", default=[], metavar="STEP=REASON",
                    help="a failure of STEP is reported as KNOWN, not failed (repeatable)")
    ap.add_argument("--json", metavar="FILE", help="write a JSON summary here")
    a = ap.parse_args(argv)
    known = _known(a.known_issue, ap)
    requirements = os.path.abspath(a.requirements)
    base = os.path.abspath(a.work) if a.work else tempfile.mkdtemp(prefix="bi-e2e-")
    os.makedirs(base, exist_ok=True)
    try:
        results = flow(_command(a.runner, requirements), base)
    finally:
        if not a.work:
            shutil.rmtree(base, ignore_errors=True)
    code, lines = verdict(results, known)
    print("\n".join(lines))
    if a.json:
        summary = {"runner": a.runner, "requirements": requirements if a.runner == "uv" else None,
                   "python": platform.python_version(), "platform": platform.platform(),
                   "browser_version": browser_version(render_png.find_browser()), "results": results, "known": known}
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump(summary, fh, indent=1)
            fh.write("\n")
    return code


if __name__ == "__main__":
    sys.exit(main())
