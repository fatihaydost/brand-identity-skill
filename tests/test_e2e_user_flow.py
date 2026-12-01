"""tools/e2e_user_flow.py: the verdict over step results, and the whole user flow run once (needs a browser)."""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import subprocess
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "skills", "brand-identity", "scripts")
sys.path.insert(0, SCRIPTS)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import e2e_user_flow as e2e  # noqa: E402
import render_png  # noqa: E402

HAS_BROWSER = bool(render_png.find_browser())
WINDOWS_SITE_EXTRACT = "#8 Chrome sandbox crash on Windows"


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


class BrowserVersion(unittest.TestCase):
    def test_windows_reads_the_file_version(self):
        done = subprocess.CompletedProcess([], 0, stdout="Google Chrome 131.0.6778.86\r\n", stderr="")
        with mock.patch.object(e2e.os, "name", "nt"), \
                mock.patch.object(e2e.subprocess, "run", return_value=done) as run:
            self.assertEqual(e2e.browser_version(r"C:\Program Files\Google\it's\chrome.exe"),
                             "Google Chrome 131.0.6778.86")
        cmd = run.call_args.args[0]
        self.assertEqual(cmd[0], "powershell")
        self.assertIn("(Get-Item -LiteralPath 'C:\\Program Files\\Google\\it''s\\chrome.exe').VersionInfo", cmd[-1])

    def test_windows_failure_is_none(self):
        with mock.patch.object(e2e.os, "name", "nt"), \
                mock.patch.object(e2e.subprocess, "run", side_effect=OSError("no powershell")):
            self.assertIsNone(e2e.browser_version(r"C:\chrome.exe"))
        empty = subprocess.CompletedProcess([], 1, stdout="", stderr="boom")
        with mock.patch.object(e2e.os, "name", "nt"), mock.patch.object(e2e.subprocess, "run", return_value=empty):
            self.assertIsNone(e2e.browser_version(r"C:\chrome.exe"))

    def test_elsewhere_asks_the_browser(self):
        done = subprocess.CompletedProcess([], 0, stdout="Google Chrome 158.0.8127.88\n", stderr="")
        with mock.patch.object(e2e.os, "name", "posix"), \
                mock.patch.object(e2e.subprocess, "run", return_value=done) as run:
            self.assertEqual(e2e.browser_version("/usr/bin/google-chrome"), "Google Chrome 158.0.8127.88")
        self.assertEqual(run.call_args.args[0], ["/usr/bin/google-chrome", "--version"])

    def test_no_browser_is_none(self):
        self.assertIsNone(e2e.browser_version(None))


@unittest.skipUnless(HAS_BROWSER, "no Chromium-based browser")
class Flow(unittest.TestCase):
    def test_python_runner_end_to_end(self):
        tmp = tempfile.mkdtemp(prefix="bi-e2e-test-")
        self.addCleanup(shutil.rmtree, tmp, True)
        out = os.path.join(tmp, "e2e.json")
        with contextlib.redirect_stdout(io.StringIO()) as printed:
            code = e2e.main(["--runner", "python", "--work", tmp, "--json", out, *self.known_issue()])
        self.assertEqual(code, 0, printed.getvalue())
        with open(out, encoding="utf-8") as fh:
            summary = json.load(fh)
        self.assertEqual([r["step"] for r in summary["results"]], list(e2e.STEPS))
        paths = ["logo-sheet.png", "board.png", "review.png", "table.md", "sets/A/identity.json",
                 "kit/A/e2e-flow-guidelines.pdf", "kit/A/tokens/tokens.css"]
        for r in summary["results"]:
            ok = (r["exit"], r["missing"]) == (0, [])
            if r["step"] == "site-extract" and os.name == "nt" and not ok:
                # Known issue #8: on Windows site extract is reported, not failed (the workflow's policy).
                self.assertIn("KNOWN site-extract: " + WINDOWS_SITE_EXTRACT, printed.getvalue())
                continue
            self.assertTrue(ok, r)
            if r["step"] == "site-extract":
                paths.append("site/extract.json")
        work = os.path.join(tmp, "brand-identity", "e2e-flow")
        for path in paths:
            self.assertTrue(os.path.isfile(os.path.join(work, path)), path)
        self.assertTrue(summary["platform"])
        self.assertTrue(summary["browser_version"])

    @staticmethod
    def known_issue():
        return ["--known-issue", "site-extract=" + WINDOWS_SITE_EXTRACT] if os.name == "nt" else []


if __name__ == "__main__":
    unittest.main()
