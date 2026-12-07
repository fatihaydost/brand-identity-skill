"""browserlib: one browser candidate list for the render path and the site tool, BRAND_IDENTITY_BROWSER as the whole
list when it is set, CHROMIUM_PATH as a hint ahead of discovery, and the import direction (browserlib never loads
render_png; the old cdplib module is gone).
"""
import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "skills", "brand-identity", "scripts")
sys.dont_write_bytecode = True
sys.path.insert(0, SCRIPTS)
import browserlib  # noqa: E402

linux_only = unittest.skipUnless(sys.platform.startswith("linux"), "PATH and the Playwright cache layout of Linux")
posix_only = unittest.skipIf(os.name == "nt", "symbolic links need privileges on Windows")


class _Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bi-browserlib-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def fake(self, *parts):
        """An executable file standing in for a browser (it never starts)."""
        path = os.path.join(self.tmp, *parts)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        Path(path).write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
        return path

    def env(self, **values):
        """os.environ without the browser variables, plus `values`, for the rest of the test."""
        env = {k: v for k, v in os.environ.items() if k not in ("BRAND_IDENTITY_BROWSER", "CHROMIUM_PATH")}
        env.update(values)
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def discovery(self):
        """A Linux machine with only these browsers: brave, chromium, google-chrome and microsoft-edge on PATH, a
        Playwright Chromium and headless shell (revision 1200) in PLAYWRIGHT_BROWSERS_PATH, an empty default cache."""
        bin_dir = os.path.join(self.tmp, "bin")
        made = {n: self.fake("bin", n) for n in ("brave", "chromium", "google-chrome", "microsoft-edge")}
        made["pw"] = self.fake("pw", "chromium-1200", "chrome-linux", "chrome")
        made["shell"] = self.fake("pw", "chromium_headless_shell-1200", "chrome-linux", "chrome-headless-shell")
        os.makedirs(os.path.join(self.tmp, "xdg"))
        values = dict(PATH=bin_dir, PLAYWRIGHT_BROWSERS_PATH=os.path.join(self.tmp, "pw"),
                      XDG_CACHE_HOME=os.path.join(self.tmp, "xdg"))
        return made, values


class Candidates(_Tmp):
    def test_env_list_is_the_whole_list(self):
        a, b = self.fake("a", "chrome"), self.fake("b", "chrome")
        self.env()
        self.assertFalse(browserlib.pinned())
        self.env(BRAND_IDENTITY_BROWSER=a + os.pathsep + b)
        self.assertEqual(browserlib.candidates(), [a, b])
        self.assertTrue(browserlib.pinned())
        self.env(BRAND_IDENTITY_BROWSER="  ", CHROMIUM_PATH=a)  # a blank value is no value
        self.assertFalse(browserlib.pinned())
        self.assertEqual(browserlib.candidates()[:1], [a])

    def test_env_naming_no_existing_file_is_empty_and_says_so(self):
        missing = os.path.join(self.tmp, "missing", "chrome")
        self.env(BRAND_IDENTITY_BROWSER=missing)
        self.assertEqual(browserlib.candidates(), [])
        r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "render_png.py"), "--which"], capture_output=True,
                           text=True, encoding="utf-8", stdin=subprocess.DEVNULL, timeout=60)
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn("BRAND_IDENTITY_BROWSER", r.stderr)

    @linux_only
    def test_order_is_chrome_chromium_edge_playwright_brave_shell(self):
        made, values = self.discovery()
        self.env(**values)
        self.assertEqual(browserlib.candidates(),
                         [made["google-chrome"], made["chromium"], made["microsoft-edge"], made["pw"], made["brave"],
                          made["shell"]])
        self.assertFalse(browserlib.pinned())

    @linux_only
    def test_chromium_path_is_a_hint_ahead_of_discovery(self):
        made, values = self.discovery()
        hint = self.fake("hint", "chrome")
        self.env(CHROMIUM_PATH=hint, **values)
        self.assertEqual(browserlib.candidates(),
                         [hint, made["google-chrome"], made["chromium"], made["microsoft-edge"], made["pw"],
                          made["brave"], made["shell"]])
        self.assertFalse(browserlib.pinned())
        pinned = self.fake("pinned", "chrome")
        self.env(CHROMIUM_PATH=hint, BRAND_IDENTITY_BROWSER=pinned, **values)
        self.assertEqual(browserlib.candidates(), [pinned])

    @posix_only
    def test_same_file_under_two_names_is_listed_once(self):
        a = self.fake("a", "chrome")
        b = os.path.join(self.tmp, "b-chrome")
        os.symlink(a, b)
        self.env(BRAND_IDENTITY_BROWSER=os.pathsep.join([a, b, a]))
        self.assertEqual(browserlib.candidates(), [a])

    def test_none_hides_every_browser(self):
        self.env(BRAND_IDENTITY_BROWSER="NONE", CHROMIUM_PATH=self.fake("hint", "chrome"))
        self.assertTrue(browserlib.browser_hidden())
        self.assertEqual(browserlib.candidates(), [])

    def test_render_path_and_site_tool_list_the_same_browsers(self):
        listed = [self.fake("c", "chrome"), self.fake("a", "chrome"), self.fake("b", "chrome")]
        env = {k: v for k, v in os.environ.items() if k not in ("BRAND_IDENTITY_BROWSER", "CHROMIUM_PATH")}
        env["BRAND_IDENTITY_BROWSER"] = os.pathsep.join(listed)
        run = dict(capture_output=True, text=True, encoding="utf-8", env=env, stdin=subprocess.DEVNULL, timeout=120)
        which = subprocess.run([sys.executable, os.path.join(SCRIPTS, "render_png.py"), "--which"], **run)
        self.assertEqual(which.returncode, 0, which.stdout + which.stderr)
        also = [ln.split("also: ", 1)[1] for ln in which.stderr.splitlines() if ln.startswith("  also: ")]
        render_list = which.stdout.splitlines()[:1] + also
        check = subprocess.run([sys.executable, os.path.join(SCRIPTS, "site_palette.py"), "check"], **run)
        site_list = json.loads(check.stdout)["browsers"]
        self.assertEqual(render_list, listed)
        self.assertEqual(site_list, render_list)


class NextCandidate(_Tmp):
    def test_next_skips_the_dead_and_ends_with_none(self):
        a, b, c = self.fake("a", "chrome"), self.fake("b", "chrome"), self.fake("c", "chrome")
        self.env(BRAND_IDENTITY_BROWSER=os.pathsep.join([a, b, c]))
        with mock.patch.object(browserlib, "_DEAD", {os.path.realpath(b): f"{b}: exited"}, create=True):
            self.assertEqual(browserlib.next_candidate(a), c)
            self.assertIsNone(browserlib.next_candidate(c))
            self.assertIsNone(browserlib.next_candidate(self.fake("elsewhere", "chrome")))


class Imports(unittest.TestCase):
    def test_cdplib_is_gone(self):
        self.assertIsNone(importlib.util.find_spec("cdplib"))
        this = os.path.abspath(__file__)
        found = []
        for top in (SCRIPTS, os.path.join(ROOT, "tests"), os.path.join(ROOT, "tools")):
            for folder, dirs, files in os.walk(top):
                dirs[:] = [d for d in dirs if d != "__pycache__"]
                for name in files:
                    path = os.path.join(folder, name)
                    if os.path.abspath(path) == this:
                        continue
                    with open(path, "rb") as fh:
                        if b"cdplib" in fh.read():
                            found.append(os.path.relpath(path, ROOT))
        self.assertEqual(found, [])

    def test_browserlib_does_not_load_render_png(self):
        code = (f"import sys; sys.path.insert(0, {SCRIPTS!r}); import browserlib; "
                "print('render_png' in sys.modules)")
        r = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, encoding="utf-8",
                           stdin=subprocess.DEVNULL, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "False")


if __name__ == "__main__":
    unittest.main()
