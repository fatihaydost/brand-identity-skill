#!/usr/bin/env python3
"""Benchmark `brand.py build` on an offline three-set draft (fixture fonts, no downloads).

  python tools/bench_build.py [--out FILE] [--keep]

Runs, each in a fresh interpreter whose wall time is measured (start-up included):
  cold     empty work folder, empty XDG_CACHE_HOME
  noop     the same build again with nothing changed
  sets_b   set B renamed, then `build --sets B`; files of sets/A and sets/C that changed -> other_sets_touched
Per run: seconds, exit, card_renders (sets/*/card.png in `rendered`), rendered, skipped, browser_launches.
Output: JSON `brand-identity/bench@1` to --out or stdout.
"""
import argparse
import contextlib
import io
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "skills", "brand-identity", "scripts")
EXAMPLE = os.path.join(ROOT, "skills", "brand-identity", "templates", "sets.example.json")
FONTS = os.path.join(ROOT, "tests", "fixtures", "fonts")
SCHEMA = "brand-identity/bench@1"
CARD = re.compile(r"^sets/[^/]+/card\.png$")


def offline_draft(n=3):
    """sets.example.json with every face pointed at a fixture file (no downloads)."""
    with open(EXAMPLE, encoding="utf-8") as fh:
        draft = json.load(fh)
    draft["sets"] = draft["sets"][:n]
    files = {"Outfit": os.path.join(FONTS, "Outfit[wght].ttf"), "Arvo": os.path.join(FONTS, "Arvo-Regular.ttf")}
    for s in draft["sets"]:
        for role in ("display", "text"):
            face = s["identity"]["type"][role]
            face["file"] = files.get(face["family"], files["Outfit"])
            face["source"] = "user"
            face["license"] = "OFL-1.1"
            if face["family"] == "Arvo":
                face["location"] = {}
                face["weights"] = [400]
    return draft


def child(work, rest):
    """In-process `brand.py build WORK --json *rest` with browser launches counted; one JSON line on stdout."""
    sys.path.insert(0, SCRIPTS)
    import brand
    import render_png
    launches = [0]
    real = render_png._launch

    def counted(*a, **kw):
        launches[0] += 1
        return real(*a, **kw)

    render_png._launch = counted
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            code = brand.main(["build", work, "--json", *rest])
        except SystemExit as e:
            code = e.code if isinstance(e.code, int) else 1
    try:
        build = json.loads(buf.getvalue())
    except ValueError:
        build = None
    print(json.dumps({"exit": code, "build": build, "launches": launches[0]}))
    return 0


def snapshot(root, subdirs):
    out = {}
    for sub in subdirs:
        for d, _dirs, files in os.walk(os.path.join(root, sub)):
            for name in files:
                p = os.path.join(d, name)
                st = os.stat(p)
                out[os.path.relpath(p, root).replace(os.sep, "/")] = (st.st_mtime_ns, st.st_size)
    return out


def _run(work, env, *rest):
    t0 = time.perf_counter()
    r = subprocess.run([sys.executable, os.path.abspath(__file__), "--child", work, *rest],
                       env=env, capture_output=True, text=True)
    seconds = round(time.perf_counter() - t0, 2)
    try:
        res = json.loads(r.stdout.strip().splitlines()[-1])
    except (IndexError, ValueError):
        sys.stderr.write(r.stdout + r.stderr)
        res = {"exit": r.returncode, "build": None, "launches": None}
    build = (res.get("build") or {}).get("_build") or {}
    rendered = build.get("rendered") or []
    return {"seconds": seconds, "exit": res["exit"], "card_renders": sum(1 for p in rendered if CARD.match(p)),
            "rendered": rendered, "skipped": build.get("skipped") or [], "browser_launches": res["launches"]}


def _machine():
    sys.path.insert(0, SCRIPTS)
    import render_png
    browser = render_png.find_browser()
    version = None
    if browser:
        try:
            version = subprocess.run([browser, "--version"], capture_output=True, text=True,
                                     timeout=20).stdout.strip() or None
        except (OSError, subprocess.SubprocessError):
            version = None
    return {"platform": platform.platform(), "python": platform.python_version(), "cpus": os.cpu_count(),
            "browser": browser, "browser_version": version}


def _commit():
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True,
                              text=True).stdout.strip() or None
    except OSError:
        return None


def bench(keep=False):
    tmp = tempfile.mkdtemp(prefix="bi-bench-")
    try:
        cache = os.path.join(tmp, "xdg-cache")
        os.makedirs(cache)
        env = {**os.environ, "XDG_CACHE_HOME": cache}
        r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "brand.py"), "init", "Ferrow", "--sets", "3",
                            "--langs", "en", "--numbers"], cwd=tmp, env=env, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f"brand.py init failed: {r.stderr.strip()}")
        work = os.path.join(tmp, "brand-identity", "ferrow")
        draft = offline_draft(3)
        sets_json = os.path.join(work, "sets.json")
        with open(sets_json, "w", encoding="utf-8") as fh:
            json.dump(draft, fh)
        runs = {"cold": _run(work, env), "noop": _run(work, env)}
        draft["sets"][1]["identity"]["set"]["name"] += " II"
        with open(sets_json, "w", encoding="utf-8") as fh:
            json.dump(draft, fh)
        others = ("sets/A", "sets/C")
        before = snapshot(work, others)
        runs["sets_b"] = _run(work, env, "--sets", "B")
        after = snapshot(work, others)
        runs["sets_b"]["other_sets_touched"] = sorted(p for p in set(before) | set(after)
                                                      if before.get(p) != after.get(p))
        return {"schema": SCHEMA, "commit": _commit(), "machine": _machine(), "runs": runs}
    finally:
        if keep:
            print(f"kept: {tmp}", file=sys.stderr)
        else:
            shutil.rmtree(tmp, ignore_errors=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", metavar="FILE", help="write the JSON here (default: stdout)")
    ap.add_argument("--keep", action="store_true", help="keep the temporary work folder")
    ap.add_argument("--child", nargs=argparse.REMAINDER, metavar="WORK",
                    help="internal: run one build in this process (WORK, then build arguments)")
    a = ap.parse_args(argv)
    if a.child is not None:
        if not a.child:
            ap.error("--child needs WORK")
        return child(a.child[0], a.child[1:])
    text = json.dumps(bench(a.keep), indent=1)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
