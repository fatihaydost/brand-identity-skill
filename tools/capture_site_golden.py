#!/usr/bin/env python3
"""Capture golden JSON of the site tool (scripts/site_palette.py) on the fixture pages in tests/site/fixtures.

  python tools/capture_site_golden.py [--code REF] [--out DIR] [--browser PATH]

The golden is always captured from the code at --code (default af7ba40), extracted with git archive, never from
the working tree: tests/test_site_golden.py runs the working tree's site tool against it. Every run gets the
browser as BRAND_IDENTITY_BROWSER, so a different browser pick does not look like a code change.
Per case: tests/site/golden/<case>.json = {"_meta": {"code", "platform", "machine", "browser", "browser_version"},
"result": {"stdout": [parsed --json stdout or None per step], "files": {relpath: parsed JSON | SVG text}}}, with
paths replaced by <OUT>, <FIXTURES>, <ROOT> and the TIMESTAMP_KEYS dropped.
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import NamedTuple

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(ROOT, "tests", "site", "fixtures")
GOLDEN = os.path.join(ROOT, "tests", "site", "golden")
CODE = "af7ba40"
TIMESTAMP_KEYS = {"createdAt", "extractedAt", "measuredAt", "appliedAt"}


class Case(NamedTuple):
    name: str
    steps: list[list[str]]  # site_palette.py arguments with {OUT}, {FIX}, {PALETTE}, {IDENTITY} placeholders
    files: list[str]        # JSON / SVG files to collect, relative to OUT


CASES = [
    Case("extract-cafe", [["extract", "{FIX}/cafe.html", "--out", "{OUT}"]], ["extract.json", "logo.svg"]),
    Case("apply-cafe-palette", [["apply", "{FIX}/cafe.html", "--palette", "{PALETTE}", "--out", "{OUT}", "--json"]],
         ["extract.json", "logo.svg", "harbor/apply.json"]),
    Case("apply-darkable-dark",
         [["apply", "{FIX}/darkable.html", "--palette", "{PALETTE}", "--mode", "dark", "--out", "{OUT}", "--json"]],
         ["extract.json", "harbor/apply-dark.json"]),
    Case("competitors-walls",
         [["competitors", "{FIX}/blocked.html", "{FIX}/access-denied.html", "{FIX}/cafe.html", "--out", "{OUT}",
           "--json"]],
         ["competitors.json"]),
    Case("identity-site",
         [["extract", "{FIX}/identity-site.html", "--out", "{OUT}"],
          ["apply", "{FIX}/identity-site.html", "--identity", "{IDENTITY}", "--out", "{OUT}", "--json"]],
         ["extract.json", "logo.svg", "a-night-ledger/apply.json"]),
    Case("extract-svg-logo", [["extract", "{FIX}/svg-logo.html", "--out", "{OUT}"]],
         ["extract.json", "logo.svg", "logo-dark.svg"]),
]


def make_identity_set(work):
    """The set tests/test_site_palette.make_set(work, mono=True) builds (one fixture definition); its identity.json."""
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    from tests.test_site_palette import make_set
    return make_set(work, mono=True)


def code_root(tool):
    """Checkout root of a .../skills/brand-identity/scripts/site_palette.py."""
    return str(Path(tool).resolve().parents[3])


def run_case(case, tool, out, env):
    os.makedirs(out, exist_ok=True)
    palette = os.path.join(os.path.dirname(os.path.dirname(tool)), "templates", "palette.example.json")
    values = {"{OUT}": out, "{FIX}": Path(FIXTURES).as_uri(), "{PALETTE}": palette}
    stdout = []
    for step in case.steps:
        if "{IDENTITY}" in step and "{IDENTITY}" not in values:
            values["{IDENTITY}"] = make_identity_set(out)
        args = []
        for a in step:
            for k, v in values.items():
                a = a.replace(k, v)
            args.append(a)
        r = subprocess.run([sys.executable, tool, *args], capture_output=True, text=True, encoding="utf-8",
                           stdin=subprocess.DEVNULL, env=env, timeout=600)
        if r.returncode != 0:
            raise RuntimeError(f"{case.name}: site_palette.py {' '.join(args)} exited {r.returncode}\n{r.stderr}")
        stdout.append(json.loads(r.stdout) if "--json" in step else None)
    files = {}
    for rel in case.files:
        path = os.path.join(out, *rel.split("/"))
        if not os.path.isfile(path):
            files[rel] = None
            continue
        with open(path, encoding="utf-8") as fh:
            files[rel] = json.load(fh) if rel.endswith(".json") else fh.read()
    return {"stdout": stdout, "files": files}


def normalize(obj, subs):
    """Replace every subs key in strings (longest first) and drop the TIMESTAMP_KEYS."""
    if isinstance(obj, dict):
        return {normalize(k, subs): normalize(v, subs) for k, v in obj.items() if k not in TIMESTAMP_KEYS}
    if isinstance(obj, list):
        return [normalize(v, subs) for v in obj]
    if isinstance(obj, str):
        for k in sorted(subs, key=len, reverse=True):
            obj = obj.replace(k, subs[k])
        return obj
    return obj


def capture_case(case, tool, browser, out):
    """run_case with the browser pinned, normalized: what a golden's "result" holds."""
    env = dict(os.environ, BRAND_IDENTITY_BROWSER=browser)
    result = run_case(case, tool, out, env)
    subs = {out: "<OUT>", FIXTURES: "<FIXTURES>", Path(FIXTURES).as_uri(): "<FIXTURES>",
            ROOT: "<ROOT>", code_root(tool): "<ROOT>"}
    return normalize(result, subs)


def machine_id():
    """12 hex chars of a salted sha256 of this machine's id (/etc/machine-id, else the host name), or "" when
    neither is readable. The golden depends on the machine's fonts and rasteriser, not only on the browser, so
    tests/test_site_golden.py runs it only on the machine that captured it. The raw id never leaves the machine."""
    raw = ""
    for path in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
        try:
            with open(path, encoding="utf-8") as fh:
                raw = fh.read().strip()
        except OSError:
            continue
        if raw:
            break
    if not raw:
        import platform
        raw = platform.node()
    return hashlib.sha256(f"brand-identity-site-golden\n{raw}".encode()).hexdigest()[:12] if raw else ""


def browser_version(browser):
    return subprocess.run([browser, "--version"], capture_output=True, text=True, stdin=subprocess.DEVNULL,
                          timeout=60).stdout.strip()


def home_collapsed(path):
    home = os.path.expanduser("~")
    return "~" + path[len(home):] if path == home or path.startswith(home + os.sep) else path


def extract_code(ref, dest):
    """Extract skills/brand-identity at the git ref into dest; return its site_palette.py."""
    archive = subprocess.Popen(["git", "-C", ROOT, "archive", ref, "skills/brand-identity"], stdout=subprocess.PIPE)
    untar = subprocess.run(["tar", "-x", "-C", dest], stdin=archive.stdout)
    archive.stdout.close()
    if archive.wait() != 0 or untar.returncode != 0:
        raise SystemExit(f"error: cannot extract skills/brand-identity at {ref!r} from {ROOT}")
    return os.path.join(dest, "skills", "brand-identity", "scripts", "site_palette.py")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Capture golden JSON of site_palette.py on the fixture pages.")
    ap.add_argument("--code", default=CODE, help=f"git ref of the code to capture from (default {CODE})")
    ap.add_argument("--out", default=GOLDEN, help="golden directory (default tests/site/golden)")
    ap.add_argument("--browser", help="browser binary (default render_png.find_browser())")
    args = ap.parse_args(argv)
    browser = args.browser
    if not browser:
        sys.path.insert(0, os.path.join(ROOT, "skills", "brand-identity", "scripts"))
        import render_png
        browser = render_png.find_browser()
        if not browser:
            raise SystemExit("error: " + render_png.NO_BROWSER)
    browser = os.path.abspath(browser)
    meta = {"code": args.code, "platform": sys.platform, "machine": machine_id(), "browser": home_collapsed(browser),
            "browser_version": browser_version(browser)}
    os.makedirs(args.out, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="bi-golden-") as tmp:
        code = os.path.join(tmp, "code")
        os.makedirs(code)
        tool = extract_code(args.code, code)
        for case in CASES:
            result = capture_case(case, tool, browser, os.path.join(tmp, "out", case.name))
            with open(os.path.join(args.out, f"{case.name}.json"), "w", encoding="utf-8", newline="\n") as fh:
                json.dump({"_meta": meta, "result": result}, fh, indent=2, ensure_ascii=False)
                fh.write("\n")
            print(f"{case.name}: {os.path.join(args.out, case.name + '.json')}")


if __name__ == "__main__":
    main()
