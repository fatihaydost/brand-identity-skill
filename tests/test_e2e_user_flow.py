"""tools/e2e_user_flow.py: the verdict over step results, and the whole user flow run once (needs a browser)."""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "skills", "brand-identity", "scripts")
sys.path.insert(0, SCRIPTS)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import e2e_user_flow as e2e  # noqa: E402
import render_png  # noqa: E402

HAS_BROWSER = bool(render_png.find_browser())


def result(step, exit=0, missing=()):
    return {"step": step, "exit": exit, "seconds": 1.5, "missing": list(missing)}


class Verdict(unittest.TestCase):
    def test_all_ok(self):
        code, lines = e2e.verdict([result(s) for s in e2e.STEPS], {})
        self.assertEqual(code, 0)
        self.assertEqual(len(lines), 6)
        for line in lines:
            self.assertTrue(line.startswith("ok "), line)

    def test_failure_fails(self):
        results = [result(s, exit=1 if s == "build" else 0) for s in e2e.STEPS]
        code, lines = e2e.verdict(results, {})
        self.assertEqual(code, 1)
        self.assertIn("FAIL build", lines)

    def test_known_issue_is_reported_not_failed(self):
        results = [result(s, exit=1 if s == "site-extract" else 0) for s in e2e.STEPS]
        code, lines = e2e.verdict(results, {"site-extract": "#8"})
        self.assertEqual(code, 0)
        self.assertIn("KNOWN site-extract: #8", lines)

    def test_missing_file_fails(self):
        results = [result(s, missing=["kit/A/tokens/tokens.css"] if s == "kit" else ()) for s in e2e.STEPS]
        code, _lines = e2e.verdict(results, {})
        self.assertEqual(code, 1)


@unittest.skipUnless(HAS_BROWSER, "no Chromium-based browser")
class Flow(unittest.TestCase):
    def test_python_runner_end_to_end(self):
        tmp = tempfile.mkdtemp(prefix="bi-e2e-test-")
        self.addCleanup(shutil.rmtree, tmp, True)
        out = os.path.join(tmp, "e2e.json")
        with contextlib.redirect_stdout(io.StringIO()) as printed:
            code = e2e.main(["--runner", "python", "--work", tmp, "--json", out])
        self.assertEqual(code, 0, printed.getvalue())
        with open(out, encoding="utf-8") as fh:
            summary = json.load(fh)
        self.assertEqual([r["step"] for r in summary["results"]], list(e2e.STEPS))
        for r in summary["results"]:
            self.assertEqual((r["exit"], r["missing"]), (0, []), r)
        work = os.path.join(tmp, "brand-identity", "e2e-flow")
        for path in ("logo-sheet.png", "board.png", "review.png", "table.md", "sets/A/identity.json",
                     "kit/A/e2e-flow-guidelines.pdf", "kit/A/tokens/tokens.css", "site/extract.json"):
            self.assertTrue(os.path.isfile(os.path.join(work, path)), path)
        self.assertTrue(summary["platform"])
        self.assertTrue(summary["browser_version"])


if __name__ == "__main__":
    unittest.main()
