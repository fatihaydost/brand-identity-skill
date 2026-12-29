#!/usr/bin/env python3
"""Run the skill's command flow end to end: init, draft, logos, build, kit, site extract.

  python tools/e2e_user_flow.py [--runner uv|hop|python] [--requirements FILE] [--work DIR]
                                [--known-issue STEP=REASON]... [--json FILE]

Each step runs `brand.py` in a fresh interpreter and is ok when it exits 0 within 600 s (a timed-out step exits
124) and wrote its expected files. Runners:
  uv      `uv run --no-project --with-requirements FILE python brand.py`: the environment the scripts build for
          themselves when their packages are missing, started directly;
  hop     the python of a clean venv (no packages), so brand.py's own self-install (pydeps.ensure) re-runs it
          through uv with requirements.txt, the path a user without the packages takes on first use;
          --requirements is not used;
  python  this Python.
The draft uses the fixture fonts (no downloads); site extract reads tests/site/fixtures/cafe.html from a local HTTP
server. A failing step named by --known-issue is reported as KNOWN (and as a GitHub warning annotation) and does
not fail the run. Exit 0 when every step is ok or known, 1 otherwise.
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
import pydeps  # noqa: E402
import render_png  # noqa: E402

STEP_TIMEOUT = 600  # seconds per step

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


def report(lines):
    """Print the verdict lines; a fired known issue also becomes a GitHub warning annotation."""
    for line in lines:
        print(line)
        if line.startswith("KNOWN "):
            print(f"::warning title=Known issue::{line[len('KNOWN '):]}")


def _command(runner, requirements, hop_python=None):
    if runner == "uv":
        return ["uv", "run", "--no-project", "--with-requirements", requirements, "python", BRAND]
    if runner == "hop":
        return [hop_python, BRAND]
    return [sys.executable, BRAND]


def clean_venv(path):
    """Create a venv without packages at `path`; returns its python."""
    subprocess.run([sys.executable, "-m", "venv", path], check=True)
    return os.path.join(path, "Scripts", "python.exe") if os.name == "nt" else os.path.join(path, "bin", "python")


def step_env(runner):
    """Environment for the steps: for hop without the re-run marker, so pydeps.ensure() hops; else inherited."""
    if runner != "hop":
        return None
    return {k: v for k, v in os.environ.items() if k != pydeps.ENV_FLAG}


def run_step(cmd, args, cwd=None, env=None, timeout=STEP_TIMEOUT):
    """Run `cmd args`; its exit code, or 124 when it runs past `timeout` seconds. Output goes to stderr on failure.

    The output is read from a file, not a pipe, so a browser left behind by a killed step cannot block the read.
    """
    with tempfile.TemporaryFile() as out:
        try:
            code = subprocess.run([*cmd, *args], cwd=cwd, env=env, stdout=out, stderr=subprocess.STDOUT,
                                  timeout=timeout).returncode
            status = f"exit {code}"
        except subprocess.TimeoutExpired:
            code, status = 124, f"timed out after {timeout} s"
        if code != 0:
            out.seek(0)
            text = out.read().decode("utf-8", "replace")
            sys.stderr.write(f"$ brand.py {' '.join(args)} -> {status}\n{text}\n")
    return code


def _windows_file_version(path):
    """ProductName + ProductVersion via Windows version.dll (no PowerShell subprocess), or None."""
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes

    try:
        ver = ctypes.WinDLL("version", use_last_error=True)
    except OSError:
        return None
    ver.GetFileVersionInfoSizeW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
    ver.GetFileVersionInfoSizeW.restype = wintypes.DWORD
    ver.GetFileVersionInfoW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID]
    ver.GetFileVersionInfoW.restype = wintypes.BOOL
    ver.VerQueryValueW.argtypes = [wintypes.LPCVOID, wintypes.LPCWSTR, ctypes.POINTER(wintypes.LPVOID),
                                   ctypes.POINTER(wintypes.UINT)]
    ver.VerQueryValueW.restype = wintypes.BOOL

    dummy = wintypes.DWORD(0)
    size = ver.GetFileVersionInfoSizeW(path, ctypes.byref(dummy))
    if not size:
        return None
    buf = ctypes.create_string_buffer(size)
    if not ver.GetFileVersionInfoW(path, 0, size, buf):
        return None

    def query_str(subblock):
        ptr = wintypes.LPVOID()
        length = wintypes.UINT(0)
        ok = ver.VerQueryValueW(buf, subblock, ctypes.byref(ptr), ctypes.byref(length))
        if not ok or not ptr.value or not length.value:
            return ""
        return ctypes.wstring_at(ptr.value, length.value).rstrip("\x00").strip()

    ptr = wintypes.LPVOID()
    length = wintypes.UINT(0)
    lang_cp = "040904b0"
    if (ver.VerQueryValueW(buf, r"\VarFileInfo\Translation", ctypes.byref(ptr), ctypes.byref(length))
            and ptr.value and length.value >= 4):
        pair = (wintypes.WORD * 2).from_address(ptr.value)
        lang_cp = f"{pair[0]:04x}{pair[1]:04x}"

    name = query_str(rf"\StringFileInfo\{lang_cp}\ProductName")
    version = query_str(rf"\StringFileInfo\{lang_cp}\ProductVersion")
    out = f"{name} {version}".strip()
    if out:
        return out

    ptr = wintypes.LPVOID()
    length = wintypes.UINT(0)
    if ver.VerQueryValueW(buf, "\\", ctypes.byref(ptr), ctypes.byref(length)) and ptr.value and length.value >= 24:
        dwords = (wintypes.DWORD * 6).from_address(ptr.value)
        ms, ls = dwords[2], dwords[3]
        return f"{ms >> 16}.{ms & 0xffff}.{ls >> 16}.{ls & 0xffff}"
    return None


def browser_version(browser):
    """Name and version of the browser at `browser`, or None.

    Windows Chrome/Edge print nothing for --version (GUI binaries), so there it reads the executable's file version
    through version.dll first (fast, no subprocess) and falls back to PowerShell.
    """
    if not browser:
        return None
    if os.name == "nt":
        ver = _windows_file_version(browser)
        if ver:
            return ver
        path = browser.replace("'", "''")
        script = (f"$v = (Get-Item -LiteralPath '{path}').VersionInfo; "
                  '"$($v.ProductName) $($v.ProductVersion)"')
        cmd = ["powershell", "-NoProfile", "-NonInteractive", "-Command", script]
        timeout = 60
    else:
        cmd = [browser, "--version"]
        timeout = 20
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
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


def flow(cmd, base, env=None):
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
        return run_step(cmd, args, cwd=cwd, env=env)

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
    ap.add_argument("--runner", choices=["uv", "hop", "python"], default="uv")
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
    venv = tempfile.mkdtemp(prefix="bi-e2e-hop-") if a.runner == "hop" else None
    try:
        hop_python = clean_venv(venv) if venv else None
        results = flow(_command(a.runner, requirements, hop_python), base, step_env(a.runner))
    finally:
        if venv:
            shutil.rmtree(venv, ignore_errors=True)
        if not a.work:
            shutil.rmtree(base, ignore_errors=True)
    code, lines = verdict(results, known)
    report(lines)
    if a.json:
        used = {"uv": requirements, "hop": pydeps.requirements()}.get(a.runner)
        summary = {"runner": a.runner, "requirements": used,
                   "python": platform.python_version(), "platform": platform.platform(),
                   "browser_version": browser_version(render_png.find_browser()), "results": results, "known": known,
                   "verdict": lines}
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump(summary, fh, indent=1)
            fh.write("\n")
    return code


if __name__ == "__main__":
    sys.exit(main())
