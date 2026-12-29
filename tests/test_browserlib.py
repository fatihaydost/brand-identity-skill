"""browserlib: one browser candidate list for the render path and the site tool, BRAND_IDENTITY_BROWSER as the whole
list when it is set, CHROMIUM_PATH as a hint ahead of discovery, the import direction (browserlib never loads
render_png; the old cdplib module is gone), one render session per process (session(); BRAND_IDENTITY_SESSION=off
draws with a browser per call) and no browser, child or temp folder left behind when a build is interrupted.
"""
import contextlib
import importlib.util
import io
import json
import os
import shutil
import signal
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zlib
from pathlib import Path
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "skills", "brand-identity", "scripts")
sys.dont_write_bytecode = True
sys.path.insert(0, SCRIPTS)
sys.path.append(os.path.join(ROOT, "tools"))  # bench_build (offline drafts)
import browserlib  # noqa: E402

FONTS = os.path.join(ROOT, "tests", "fixtures", "fonts")
SITE_FIXTURE = os.path.join(ROOT, "tests", "site", "fixtures", "identity-site.html")
BROWSER = (browserlib.candidates() or [None])[0]
needs_browser = unittest.skipUnless(BROWSER, "no Chromium-based browser found")
linux_only = unittest.skipUnless(sys.platform.startswith("linux"), "PATH and the Playwright cache layout of Linux")
posix_only = unittest.skipIf(os.name == "nt", "symbolic links need privileges on Windows")
posix_signals = unittest.skipIf(os.name == "nt", "SIGTERM is a POSIX signal")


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
        with mock.patch.object(browserlib, "_DEAD", {os.path.realpath(b): f"{b}: exited"}):
            self.assertEqual(browserlib.next_candidate(a), c)
            self.assertIsNone(browserlib.next_candidate(c))
            self.assertIsNone(browserlib.next_candidate(self.fake("elsewhere", "chrome")))


def write_png(path, rgb, size=(8, 8)):
    """A solid-colour 8-bit RGB PNG (stdlib only)."""
    w, h = size
    raw = b"".join(b"\0" + bytes(rgb) * w for _ in range(h))

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    Path(path).write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                           + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def png_rows(path):
    """The rows of an 8-bit RGB/RGBA PNG as lists of RGB tuples (stdlib only)."""
    d = Path(path).read_bytes()
    i, idat = 8, b""
    while i < len(d):
        n, t = struct.unpack(">I4s", d[i:i + 8])
        c = d[i + 8:i + 8 + n]
        if t == b"IHDR":
            w, h, _, ct = struct.unpack(">IIBB", c[:10])
        elif t == b"IDAT":
            idat += c
        i += 12 + n
    raw, bpp = zlib.decompress(idat), (4 if ct == 6 else 3)
    stride, prev, rows = w * bpp, bytearray(w * bpp), []
    for row in range(h):
        f, line = raw[row * (stride + 1)], bytearray(raw[row * (stride + 1) + 1:(row + 1) * (stride + 1)])
        for k in range(stride):
            a = line[k - bpp] if k >= bpp else 0
            b, c = prev[k], (prev[k - bpp] if k >= bpp else 0)
            pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
            line[k] = (line[k] + (0, a, b, (a + b) >> 1, a if pa <= pb and pa <= pc else b if pb <= pc else c)[f]) & 255
        prev = line
        rows.append([tuple(line[x * bpp:x * bpp + 3]) for x in range(w)])
    return rows


def last_painted_column(path, x0):
    """The rightmost column at or after x0 with a dark pixel (the end of the drawn text), else -1."""
    last = -1
    for row in png_rows(path):
        for x in range(x0, len(row)):
            if sum(row[x]) < 384:
                last = max(last, x)
    return last


KILL_WAIT = 60  # seconds a killed browser gets to exit (see kill())


def kill(proc):
    """Kill a browser process and wait until it has exited. On Windows kill() is TerminateProcess, which only starts
    the termination: the process is signalled once every thread has left the kernel and its handles are closed,
    which took more than 10 s once on a busy CI runner (run 48066168706; the process did exit, with code 1)."""
    proc.kill()
    proc.wait(KILL_WAIT)


@needs_browser
class Session(unittest.TestCase):
    """One render session per process: render_png.render and screenshot_html draw in it, each in its own page that is
    closed afterwards; a file changed on the same path is drawn fresh; the candidate list is read again on every
    call; a dead browser is started again once. BRAND_IDENTITY_SESSION=off draws with a browser per call."""

    def setUp(self):
        import render_png
        self.rp = render_png
        patcher = mock.patch.object(browserlib, "_DEAD", {})  # a start-up exit seen by an earlier test of this worker
        patcher.start()
        self.addCleanup(patcher.stop)
        self.tmp = tempfile.mkdtemp(prefix="bi-session-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        browserlib.close_sessions()
        self.addCleanup(browserlib.close_sessions)
        env = {k: v for k, v in os.environ.items() if k not in ("BRAND_IDENTITY_SESSION", "BRAND_IDENTITY_BROWSER")}
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.html = os.path.join(self.tmp, "page.html")
        Path(self.html).write_text("<!doctype html><body style='margin:0;background:#c2410c'></body>", encoding="utf-8")

    def render(self, name="a.png", html=None, width=64, height=48):
        out = os.path.join(self.tmp, name)
        self.rp.render(html or self.html, out, width, height, probe=False, scale=1)
        return out

    def test_two_renders_one_launch(self):
        n = len(browserlib.LAUNCHES)
        self.render("a.png")
        self.rp.screenshot_html(self.html, os.path.join(self.tmp, "b.png"), 64, 48)
        self.assertEqual(len(browserlib.LAUNCHES) - n, 1)
        with mock.patch.dict(os.environ, {"BRAND_IDENTITY_SESSION": "off"}):
            n = len(browserlib.LAUNCHES)
            self.render("c.png")
            self.rp.screenshot_html(self.html, os.path.join(self.tmp, "d.png"), 64, 48)
            self.assertEqual(len(browserlib.LAUNCHES) - n, 2)

    def page_targets(self, s):
        with s.lock:
            infos = s.browser.main.conn.call("Target.getTargets", timeout=30)["targetInfos"]
        return {t["targetId"] for t in infos if t["type"] == "page"}

    def test_no_page_target_is_left_after_a_render(self):
        s = browserlib.session()
        before = self.page_targets(s)  # the websocket transport (Windows) starts with an about:blank tab
        self.render("a.png")
        self.rp.screenshot_html(self.html, os.path.join(self.tmp, "b.png"), 64, 48)
        self.assertIs(browserlib.session(), s)
        self.assertEqual(self.page_targets(s), before)
        if s.browser.pipe:
            self.assertEqual(before, set())

    def test_a_file_changed_between_two_renders_is_drawn_fresh(self):
        img, font = os.path.join(self.tmp, "dot.png"), os.path.join(self.tmp, "face.ttf")
        html = os.path.join(self.tmp, "fresh.html")
        Path(html).write_text(
            "<!doctype html><style>@font-face{font-family:F;src:url(face.ttf)}"
            "body{margin:0;background:#fff}img{position:absolute;left:0;top:0;width:20px;height:20px}"
            "p{position:absolute;left:30px;top:0;margin:0;font:40px/1 F;color:#000;white-space:nowrap}</style>"
            "<img src='dot.png'><p>WWWWmm</p>", encoding="utf-8")
        write_png(img, (220, 0, 0))
        shutil.copyfile(os.path.join(FONTS, "Outfit[wght].ttf"), font)
        first = self.render("first.png", html, 400, 48)
        write_png(img, (0, 0, 220))
        shutil.copyfile(os.path.join(FONTS, "Arvo-Regular.ttf"), font)
        second = self.render("second.png", html, 400, 48)
        with mock.patch.dict(os.environ, {"BRAND_IDENTITY_SESSION": "off"}):
            fresh = self.render("fresh.png", html, 400, 48)
        self.assertEqual(png_rows(first)[10][10], (220, 0, 0))
        self.assertEqual(png_rows(second)[10][10], (0, 0, 220))
        self.assertNotEqual(last_painted_column(second, 30), last_painted_column(first, 30))
        self.assertEqual(last_painted_column(second, 30), last_painted_column(fresh, 30))

    def test_environment_change_is_seen(self):
        self.render("a.png")
        old = browserlib.session()
        with mock.patch.dict(os.environ, {"BRAND_IDENTITY_BROWSER": "none"}):
            with self.assertRaises(RuntimeError) as cm:
                self.render("b.png")
            self.assertEqual(str(cm.exception), browserlib.NO_BROWSER)
            with self.assertRaises(RuntimeError) as cm:
                browserlib.session()
            self.assertEqual(str(cm.exception), browserlib.NO_BROWSER)
        self.assertIsNone(old.browser.proc, "the session of a browser no longer listed was not closed")
        n = len(browserlib.LAUNCHES)
        self.assertTrue(os.path.isfile(self.render("c.png")))
        self.assertEqual(len(browserlib.LAUNCHES) - n, 1)

    def test_a_stale_session_handle_gives_cdp_error(self):
        # a caller that waited on the lock of a session another caller has since closed and replaced
        s = browserlib.session()
        s.close()
        with self.assertRaises(browserlib.CDPError):
            with s.page(64, 48):
                pass

    def test_render_retries_when_its_session_is_closed_before_it_draws(self):
        # session() returned, then another thread closed that session before this caller got the lock
        real = browserlib.session
        calls = []

        def closed_first(executable=None):
            s = real(executable)
            if not calls:
                s.close()
            calls.append(s)
            return s
        with mock.patch.object(browserlib, "session", closed_first):
            self.assertTrue(os.path.isfile(self.render("a.png")))
        self.assertEqual(len(calls), 2)
        self.assertIsNot(calls[1], calls[0])

    def test_dead_browser_is_restarted_once(self):
        self.render("a.png")
        browserlib.session().browser.proc.kill()
        n = len(browserlib.LAUNCHES)
        out = os.path.join(self.tmp, "b.png")
        self.render("b.png")
        self.assertTrue(os.path.isfile(out))
        self.assertEqual(len(browserlib.LAUNCHES) - n, 1)
        # a replacement that dies too before it drew a page is not replaced
        dead = browserlib.session().browser.proc
        kill(dead)
        s = browserlib.session()
        self.assertTrue(s.restarted)
        kill(s.browser.proc)
        with self.assertRaises(browserlib.CDPError):
            browserlib.session()

    def test_a_browser_whose_connection_is_gone_is_restarted(self):
        # Windows: right after proc.kill() (TerminateProcess) poll() can still say "running" while the DevTools
        # socket is already reset; a session whose transport is gone is dead whatever poll() says
        self.render("a.png")
        proc = browserlib.session().browser.proc
        kill(proc)
        n = len(browserlib.LAUNCHES)
        with mock.patch.object(proc, "poll", return_value=None):
            self.assertTrue(os.path.isfile(self.render("b.png")))
        self.assertEqual(len(browserlib.LAUNCHES) - n, 1)

    def test_the_restart_budget_resets_after_a_good_page(self):
        # a long-lived process (a pytest worker) is not left without a browser by two deaths far apart
        self.render("a.png")
        dead = browserlib.session().browser.proc
        kill(dead)
        n = len(browserlib.LAUNCHES)
        self.render("b.png")  # the restarted browser draws a page
        self.assertEqual(len(browserlib.LAUNCHES) - n, 1)
        s = browserlib.session()
        self.assertFalse(s.restarted)
        kill(s.browser.proc)
        n = len(browserlib.LAUNCHES)
        self.assertTrue(os.path.isfile(self.render("c.png")))
        self.assertEqual(len(browserlib.LAUNCHES) - n, 1)

    def test_an_interrupted_close_is_finished_by_the_next_close(self):
        # a second Ctrl+C or a SIGTERM while the command's `finally` closes the session: atexit closes it again
        s = browserlib.session()
        real, calls = s.browser.close, []

        def cut_short_once():
            calls.append(1)
            if len(calls) == 1:
                raise KeyboardInterrupt
            real()
        with mock.patch.object(s.browser, "close", side_effect=cut_short_once):
            with self.assertRaises(KeyboardInterrupt):
                browserlib.close_sessions()
            self.assertIs(browserlib._SESSION, s)
            browserlib.close_sessions()
        self.assertIsNone(browserlib._SESSION)
        self.assertIsNone(s.browser.proc)


PROBE_DOC = """<!doctype html><html><head><style>
@font-face{font-family:Fixture Arvo;src:url('%(arvo)s');font-weight:400}
body{margin:0;background:#faf7f2;color:#1f1a17;font:16px/1.4 'Fixture Arvo'}
h1{margin:0;font:400 40px/1 'Fixture Arvo';color:#1f1a17}
.tiny{color:#d8d2ca}.box{width:120px;overflow:hidden;white-space:nowrap}
</style></head><body>
<h1 data-role="display">Ferrow</h1><p data-role="text">Body copy in the fixture face.</p>
<p class="tiny">low contrast line</p><div class="box">a line that is much too long for its box</div>
<svg data-logo="hero" width="80" height="32" viewBox="0 0 80 32"><rect width="80" height="32" fill="#c2410c"/></svg>
</body></html>"""

PAGES_DOC = """<!doctype html><html><head><style>
@page{size:400px 300px;margin:0}body{margin:0}
.page{width:400px;height:300px;font:24px/1 sans-serif;break-after:page}
</style></head><body>
<div class="page" data-name="cover" style="background:#0f766e;color:#fff">Cover</div>
<div class="page" data-name="colour" style="background:#c2410c;color:#fff">Colour</div>
</body></html>"""


def _probe(result):
    """A render() result without its output paths: what two renders of one document must share."""
    return {k: v for k, v in result.items() if k not in ("png", "pages", "pdf")}


@needs_browser
class Many(unittest.TestCase):
    """render_png.render_many / screenshot_many draw up to render_png.BATCH pages together in the render session, each
    page in its own window and browser context: the same results as one at a time, in job order, and one job's error
    is that job's result only."""

    def setUp(self):
        import render_png
        self.rp = render_png
        patcher = mock.patch.object(browserlib, "_DEAD", {})  # a start-up exit seen by an earlier test of this worker
        patcher.start()
        self.addCleanup(patcher.stop)
        self.tmp = tempfile.mkdtemp(prefix="bi-many-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        browserlib.close_sessions()
        self.addCleanup(browserlib.close_sessions)
        env = {k: v for k, v in os.environ.items() if k not in ("BRAND_IDENTITY_SESSION", "BRAND_IDENTITY_BROWSER")}
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def doc(self, name, text):
        path = os.path.join(self.tmp, name)
        Path(path).write_text(text, encoding="utf-8")
        return path

    def colour_doc(self, name, rgb):
        return self.doc(name, "<!doctype html><body style='margin:0;background:rgb(%d,%d,%d)'></body>" % rgb)

    def fixture_jobs(self, folder):
        arvo = Path(os.path.join(FONTS, "Arvo-Regular.ttf")).as_uri()
        probe = self.doc("probe.html", PROBE_DOC % {"arvo": arvo})
        pages = self.doc("pages.html", PAGES_DOC)
        out = os.path.join(self.tmp, folder)
        return [dict(html=probe, out=os.path.join(out, "probe.png"), width=640, height=400),
                dict(html=pages, out=os.path.join(out, "pages"), width=400, height=300, pages=True, pdf=True, scale=1),
                dict(html=SITE_FIXTURE, out=os.path.join(out, "site.png"), width=1200, height=800)]

    def test_results_match_single_renders(self):
        one = [self.rp.render(**job) for job in self.fixture_jobs("one")]
        many = self.rp.render_many(self.fixture_jobs("many"))
        self.assertEqual(len(many), 3)
        for single, together in zip(one, many):
            self.assertIsInstance(together, dict, together)
            self.assertEqual(_probe(together), _probe(single))
            pngs = lambda r: list(r.get("pages") or [r["png"]])  # noqa: E731
            self.assertEqual([self.rp.png_size(p) for p in pngs(together)], [self.rp.png_size(p) for p in pngs(single)])
            self.assertTrue(all(os.path.isfile(p) for p in pngs(together)))
        self.assertEqual(len(one[1]["pages"]), 2)
        self.assertTrue(one[0]["overflow"] and not all(t["ok"] for t in one[0]["text_contrast"]))

    def test_screenshots_match_single_screenshots(self):
        html = self.colour_doc("c.html", (15, 118, 110))
        jobs = [dict(html_path=html, png_path=os.path.join(self.tmp, "d.png"), width=300, height=200),
                dict(html_path=html, png_path=os.path.join(self.tmp, "m.png"), width=120, height=240, scale=2,
                     mobile=True),
                dict(html_path=SITE_FIXTURE, png_path=os.path.join(self.tmp, "f.png"), width=800, height=300,
                     full_page=True)]
        one = []
        for job in jobs:
            one.append(self.rp.screenshot_html(**dict(job, png_path=job["png_path"] + ".one.png")))
        many = self.rp.screenshot_many(jobs)
        self.assertEqual(many, one)
        for job in jobs:
            self.assertEqual(self.rp.png_size(job["png_path"]), self.rp.png_size(job["png_path"] + ".one.png"))

    def test_one_bad_job_does_not_fail_the_others(self):
        a, c = self.colour_doc("a.html", (200, 0, 0)), self.colour_doc("c.html", (0, 0, 200))
        jobs = [dict(html=a, out=os.path.join(self.tmp, "a.png"), width=64, height=48, probe=False, scale=1),
                dict(html=os.path.join(self.tmp, "missing.html"), out=os.path.join(self.tmp, "b.png"), width=64,
                     height=48, probe=False, scale=1),
                dict(html=c, out=os.path.join(self.tmp, "c.png"), width=64, height=48, probe=False, scale=1)]
        res = self.rp.render_many(jobs)
        self.assertEqual([type(r) for r in res], [dict, FileNotFoundError, dict])
        self.assertEqual(png_rows(res[0]["png"])[5][5], (200, 0, 0))
        self.assertEqual(png_rows(res[2]["png"])[5][5], (0, 0, 200))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "b.png")))
        shots = self.rp.screenshot_many([dict(html_path=a, png_path=os.path.join(self.tmp, "sa.png"), width=64, height=48),
                                         dict(html_path=os.path.join(self.tmp, "missing.html"),
                                              png_path=os.path.join(self.tmp, "sb.png"), width=64, height=48)])
        self.assertIsInstance(shots[0], tuple)
        self.assertIsInstance(shots[1], FileNotFoundError)

    def test_page_taller_than_the_limit_is_its_own_error(self):
        tall = self.doc("tall.html", "<!doctype html><body style='margin:0'><div class='page' data-name='tall' "
                                     f"style='width:200px;height:{self.rp.MAX_HEIGHT + 400}px;background:#0f766e'>"
                                     "</div></body>")
        a, c = self.colour_doc("a.html", (200, 0, 0)), self.colour_doc("c.html", (0, 0, 200))
        jobs = [dict(html=a, out=os.path.join(self.tmp, "a.png"), width=64, height=48, probe=False, scale=1),
                dict(html=tall, out=os.path.join(self.tmp, "tall"), width=200, height=300, pages=True, probe=False,
                     scale=1),
                dict(html=c, out=os.path.join(self.tmp, "c.png"), width=64, height=48, probe=False, scale=1)]
        res = self.rp.render_many(jobs)
        self.assertIsInstance(res[0], dict)
        self.assertIsInstance(res[1], Exception)
        self.assertIn(str(self.rp.MAX_HEIGHT), str(res[1]))
        self.assertIsInstance(res[2], dict)
        self.assertEqual(png_rows(res[2]["png"])[5][5], (0, 0, 200))
        with self.assertRaises(RuntimeError) as cm:  # one at a time: the same error
            self.rp.render(**jobs[1])
        self.assertIn(str(self.rp.MAX_HEIGHT), str(cm.exception))

    def test_more_jobs_than_one_batch_come_back_in_order(self):
        self.assertEqual(self.rp.BATCH, 4)
        colours = [(20 * i + 10, 100, 200 - 20 * i) for i in range(9)]
        jobs = [dict(html=self.colour_doc(f"p{i}.html", rgb), out=os.path.join(self.tmp, f"p{i}.png"), width=64,
                     height=48, probe=False, scale=1) for i, rgb in enumerate(colours)]
        real, batches = self.rp._draw_batch, []

        def spy(items):
            batches.append(len(items))
            return real(items)
        n = len(browserlib.LAUNCHES)
        with mock.patch.object(self.rp, "_draw_batch", spy):
            res = self.rp.render_many(jobs)
        self.assertEqual(len(res), 9)
        self.assertEqual(batches, [4, 4, 1])
        self.assertEqual(len(browserlib.LAUNCHES) - n, 1)
        for i, (r, rgb) in enumerate(zip(res, colours)):
            self.assertEqual(r["png"], os.path.abspath(jobs[i]["out"]))
            self.assertEqual(png_rows(r["png"])[5][5], rgb, i)

    def test_an_interrupt_stops_the_batches_not_started(self):
        html = self.colour_doc("a.html", (200, 0, 0))
        jobs = [dict(html_path=html, png_path=os.path.join(self.tmp, f"s{i}.png"), width=64, height=48)
                for i in range(9)]
        calls = []

        def interrupted(items):
            calls.append(len(items))
            raise KeyboardInterrupt  # a Ctrl+C (or SIGTERM's SystemExit) while the first batch draws
        with mock.patch.object(self.rp, "_draw_batch", interrupted):
            with self.assertRaises(KeyboardInterrupt):
                self.rp.screenshot_many(jobs)
        self.assertEqual(calls, [4])

    def slow_doc(self):
        """A page whose load event comes after 4 s of busy script (a batch is mid-drawing while it waits)."""
        return self.doc("slow.html", "<!doctype html><body style='margin:0;background:#0f766e'><script>"
                                     "const t = Date.now(); while (Date.now() - t < 4000) {}</script></body>")

    def kill_while_drawing(self, deaths):
        """RenderSession.page wrapped: while the slow page (width 72) of the first `deaths` batches draws, its
        browser is killed (1.5 s after the page opened)."""
        real, opened = browserlib.RenderSession.page, []

        def page(s, width, *rest, **kw):
            if width == 72 and len(opened) < deaths:
                opened.append(s.browser.proc)
                timer = threading.Timer(1.5, s.browser.proc.kill)
                timer.start()
                self.addCleanup(timer.cancel)
            return real(s, width, *rest, **kw)
        return mock.patch.object(browserlib.RenderSession, "page", page)

    def batch_jobs(self):
        a, c = self.colour_doc("a.html", (200, 0, 0)), self.colour_doc("c.html", (0, 0, 200))
        return [dict(html=a, out=os.path.join(self.tmp, "a.png"), width=64, height=48, probe=False, scale=1),
                dict(html=self.slow_doc(), out=os.path.join(self.tmp, "s.png"), width=72, height=48, probe=False,
                     scale=1),
                dict(html=c, out=os.path.join(self.tmp, "c.png"), width=64, height=48, probe=False, scale=1)]

    def test_a_browser_that_dies_mid_batch_is_restarted_once_for_the_second_attempt(self):
        self.rp.render(**dict(self.batch_jobs()[0], out=os.path.join(self.tmp, "warm.png")))  # a live session
        n = len(browserlib.LAUNCHES)
        with self.kill_while_drawing(1):
            res = self.rp.render_many(self.batch_jobs())
        self.assertEqual([type(r) for r in res], [dict, dict, dict], res)
        self.assertTrue(all(os.path.isfile(r["png"]) for r in res))
        self.assertEqual(len(browserlib.LAUNCHES) - n, 1)

    def test_a_replacement_that_dies_mid_batch_too_is_not_started_a_third_time(self):
        self.rp.render(**dict(self.batch_jobs()[0], out=os.path.join(self.tmp, "warm.png")))
        n = len(browserlib.LAUNCHES)
        with self.kill_while_drawing(2):
            res = self.rp.render_many(self.batch_jobs())
        self.assertIsInstance(res[1], RuntimeError)
        self.assertIn("could not render", str(res[1]))
        self.assertEqual(len(browserlib.LAUNCHES) - n, 1)  # the restart budget is kept: no third browser
        with self.assertRaises(browserlib.CDPError) as cm:
            browserlib.session()
        self.assertIn("died again", str(cm.exception))
        self.assertEqual(len(browserlib.LAUNCHES) - n, 1)


@needs_browser
class Prestart(unittest.TestCase):
    """prestart() starts and warms the render session in the background; the next render waits for it and uses it.
    Its failure is silent: the next render gives the start-up error."""

    def setUp(self):
        import render_png
        self.rp = render_png
        patcher = mock.patch.object(browserlib, "_DEAD", {})  # a start-up exit seen by an earlier test of this worker
        patcher.start()
        self.addCleanup(patcher.stop)
        self.tmp = tempfile.mkdtemp(prefix="bi-prestart-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        browserlib.close_sessions()
        self.addCleanup(browserlib.close_sessions)
        env = {k: v for k, v in os.environ.items() if k not in ("BRAND_IDENTITY_SESSION", "BRAND_IDENTITY_BROWSER")}
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.html = os.path.join(self.tmp, "page.html")
        Path(self.html).write_text("<!doctype html><body style='margin:0;background:#c2410c'></body>", encoding="utf-8")

    def test_the_next_render_uses_the_prestarted_browser(self):
        n = len(browserlib.LAUNCHES)
        browserlib.prestart()
        out = os.path.join(self.tmp, "a.png")
        self.rp.render(self.html, out, 64, 48, probe=False, scale=1)
        self.assertTrue(os.path.isfile(out))
        self.assertEqual(len(browserlib.LAUNCHES) - n, 1)

    def test_failure_surfaces_on_the_next_render(self):
        dead = os.path.join(self.tmp, "dead-browser")
        Path(dead).write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        os.chmod(dead, os.stat(dead).st_mode | stat.S_IXUSR)
        with mock.patch.dict(os.environ, {"BRAND_IDENTITY_BROWSER": dead}):
            browserlib.prestart()  # silent
            with self.assertRaises(RuntimeError) as cm:
                self.rp.render(self.html, os.path.join(self.tmp, "a.png"), 64, 48, probe=False, scale=1)
        self.assertIn(dead, str(cm.exception))
        self.assertIsNone(browserlib._SESSION)

    def test_nothing_starts_with_the_session_off(self):
        n = len(browserlib.LAUNCHES)
        with mock.patch.dict(os.environ, {"BRAND_IDENTITY_SESSION": "off"}):
            browserlib.prestart()
        self.assertEqual(len(browserlib.LAUNCHES), n)
        self.assertIsNone(browserlib._SESSION)

    @posix_only
    def test_a_close_does_not_wait_for_the_rest_of_the_candidates(self):
        # a SIGTERM while prestart() walks candidates that hang: close_sessions() waits for the one being started,
        # not for the whole list (each fake exits after 1.5 s, twice: with the sandbox, then with --no-sandbox)
        slow = []
        for i in range(4):
            slow.append(os.path.join(self.tmp, f"slow-{i}"))
            Path(slow[-1]).write_text("#!/bin/sh\nsleep 1.5\nexit 1\n", encoding="utf-8")
            os.chmod(slow[-1], os.stat(slow[-1]).st_mode | stat.S_IXUSR)
        n = len(browserlib.LAUNCHES)
        with mock.patch.dict(os.environ, {"BRAND_IDENTITY_BROWSER": os.pathsep.join(slow)}):
            browserlib.prestart()
            time.sleep(0.5)
            t0 = time.monotonic()
            browserlib.close_sessions()
            took = time.monotonic() - t0
        self.assertLess(took, 6)  # the whole walk: 4 x 2 x 1.5 = 12 s
        self.assertLessEqual(len(browserlib.LAUNCHES) - n, 2)
        n = len(browserlib.LAUNCHES)
        browserlib.prestart()  # the next prestart is not cancelled
        out = os.path.join(self.tmp, "a.png")
        self.rp.render(self.html, out, 64, 48, probe=False, scale=1)
        self.assertTrue(os.path.isfile(out))
        self.assertEqual(len(browserlib.LAUNCHES) - n, 1)


SWALLOW = """import signal, sys, weakref
sys.path.insert(0, {scripts!r})
import sigterm

class Obj:
    pass

def main():
    o = Obj()
    # the handler runs inside a weakref callback (as importlib's module-lock cleanup): Python prints the SystemExit
    # it raises ('Exception ignored in') and goes on
    r = weakref.ref(o, lambda _r: signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None))
    del o
    print("went on", flush=True)
    {after}
    print("after the checkpoint", flush=True)
    return 0

sys.exit(sigterm.run(main))
"""


SECOND = """import os, signal, sys, time
sys.path.insert(0, {scripts!r})
import sigterm

def main():
    try:
        os.kill(os.getpid(), signal.SIGTERM)
        time.sleep(5)
    finally:
        os.kill(os.getpid(), signal.SIGTERM)  # the group's SIGTERM, then the parent's: during the clean-up
        time.sleep(0.2)
        print("clean-up finished", flush=True)

sys.exit(sigterm.run(main))
"""


@posix_signals
class SecondSigterm(unittest.TestCase):
    def test_a_second_sigterm_does_not_cut_the_clean_up(self):
        r = subprocess.run([sys.executable, "-c", SECOND.format(scripts=SCRIPTS)], capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, timeout=60)
        self.assertEqual(r.returncode, 143, r.stderr)
        self.assertIn("clean-up finished", r.stdout)


@posix_signals
class SwallowedSigterm(unittest.TestCase):
    """A SIGTERM whose SystemExit Python swallowed (the handler ran inside a weakref callback, __del__ or a gc
    callback) still stops the command with 143: sigterm.run() ends with 143 when the signal was seen, and
    sigterm.check() stops at the next checkpoint."""

    def run_script(self, after="pass"):
        r = subprocess.run([sys.executable, "-c", SWALLOW.format(scripts=SCRIPTS, after=after)], capture_output=True,
                           text=True, stdin=subprocess.DEVNULL, timeout=60)
        self.assertIn("Exception ignored", r.stderr)  # the raise really was swallowed
        self.assertIn("SystemExit: 143", r.stderr)
        return r

    def test_a_swallowed_sigterm_still_exits_143(self):
        r = self.run_script()
        self.assertIn("went on", r.stdout)
        self.assertEqual(r.returncode, 143, r.stdout + r.stderr)

    def test_the_next_checkpoint_stops_the_command(self):
        r = self.run_script(after="sigterm.check()")
        self.assertIn("went on", r.stdout)
        self.assertNotIn("after the checkpoint", r.stdout)
        self.assertEqual(r.returncode, 143, r.stdout + r.stderr)

    def test_every_tool_entry_goes_through_sigterm_run(self):
        for name in ("brand.py", "render_png.py", "site_palette.py", "site_preview.py"):
            tail = Path(SCRIPTS, name).read_text(encoding="utf-8").rsplit('if __name__ == "__main__":', 1)[1]
            self.assertEqual(tail.strip(), "sys.exit(sigterm.run(main))", name)
        self.assertFalse(hasattr(browserlib, "sigterm_exits"))  # one implementation

    def test_a_build_stops_before_its_first_set(self):
        import bench_build
        import pipeline
        import sigterm
        tmp = tempfile.mkdtemp(prefix="bi-sigterm-")
        self.addCleanup(shutil.rmtree, tmp, True)
        env = dict(os.environ, XDG_CACHE_HOME=os.path.join(tmp, "cache"))
        subprocess.run([sys.executable, os.path.join(SCRIPTS, "brand.py"), "init", "Ferrow", "--sets", "2", "--langs",
                        "en"], cwd=tmp, env=env, check=True, capture_output=True, stdin=subprocess.DEVNULL, timeout=120)
        work = os.path.join(tmp, "brand-identity", "ferrow")
        Path(work, "sets.json").write_text(json.dumps(bench_build.offline_draft(2)), encoding="utf-8")
        with mock.patch.object(sigterm, "SEEN", [signal.SIGTERM]), \
                mock.patch.object(pipeline, "build_set", side_effect=AssertionError("a set was built")):
            with self.assertRaises(SystemExit) as cm:
                pipeline.run_build(work)
        self.assertEqual(cm.exception.code, 143)

    @needs_browser
    def test_a_batch_drawing_stops_between_batches(self):
        import render_png
        import sigterm
        tmp = tempfile.mkdtemp(prefix="bi-sigterm-")
        self.addCleanup(shutil.rmtree, tmp, True)
        html = os.path.join(tmp, "a.html")
        Path(html).write_text("<!doctype html><body></body>", encoding="utf-8")
        seen, calls = [], []

        def first_batch_then_sigterm(items):
            calls.append(len(items))
            seen.append(signal.SIGTERM)  # as the handler records it
            return {i: (64, 48, "x") for i, _job in items}, "x"
        with mock.patch.object(sigterm, "SEEN", seen), \
                mock.patch.object(render_png, "_draw_batch", first_batch_then_sigterm):
            with self.assertRaises(SystemExit) as cm:
                render_png.screenshot_many([dict(html_path=html, png_path=os.path.join(tmp, f"{i}.png"), width=64,
                                                 height=48) for i in range(9)])
        self.assertEqual(cm.exception.code, 143)
        self.assertEqual(calls, [4])

    def test_the_site_relay_stops_at_the_next_line(self):
        # a swallowed SIGTERM while site_preview relays the site tool's stderr: the child is ended at the next line,
        # not waited out
        import io
        import site_preview
        import sigterm
        tmp = tempfile.mkdtemp(prefix="bi-sigterm-")
        self.addCleanup(shutil.rmtree, tmp, True)
        child = os.path.join(tmp, "child.py")
        Path(child).write_text("import sys, time\nfor i in range(30):\n    print('line', i, file=sys.stderr, "
                               "flush=True)\n    time.sleep(1)\n", encoding="utf-8")
        t0 = time.monotonic()
        with mock.patch.object(site_preview, "SITE_TOOL", child), \
                mock.patch.object(sigterm, "SEEN", [signal.SIGTERM]), contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as cm:
                site_preview._relay([], 60)
        self.assertEqual(cm.exception.code, 143)
        self.assertLess(time.monotonic() - t0, 10)


def processes():
    """{pid: (ppid, command line)} of every process (ps; Linux and macOS). -ww: the whole command line; without it
    ps cuts it at the terminal width (COLUMNS, or 80 with no terminal), which drops a long path's tail."""
    r = subprocess.run(["ps", "-ww", "-ax", "-o", "pid=,ppid=,command="], capture_output=True, text=True,
                       timeout=30)
    out = {}
    for ln in r.stdout.splitlines():
        parts = ln.split(None, 2)
        if len(parts) == 3 and parts[0].isdigit():
            out[int(parts[0])] = (int(parts[1]), parts[2])
    return out


def wait_for(predicate, timeout, step=0.1):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        found = predicate()
        if found:
            return found
        time.sleep(step)
    return None


@posix_signals
class Relay(unittest.TestCase):
    """site_preview._relay ends its site_palette.py child when it is interrupted (no browser needed)."""

    def test_relay_ends_its_child_when_interrupted(self):
        # a child that writes nothing more (so no broken pipe would end it): only _relay can stop it
        import site_preview
        tmp = tempfile.mkdtemp(prefix="bi-relay-")
        self.addCleanup(shutil.rmtree, tmp, True)
        pid_file = os.path.join(tmp, "child.pid")
        tool = os.path.join(tmp, "tool.py")
        Path(tool).write_text("import os, sys, time\n"
                              f"open({pid_file!r}, 'w').write(str(os.getpid()))\n"
                              "print('started', file=sys.stderr, flush=True)\ntime.sleep(60)\n", encoding="utf-8")

        def interrupted(_line):
            raise KeyboardInterrupt
        with mock.patch.object(site_preview, "SITE_TOOL", tool), mock.patch.object(site_preview, "tool_line",
                                                                                   interrupted):
            t0 = time.monotonic()
            with self.assertRaises(KeyboardInterrupt):
                site_preview._relay([], 120)
        # without the stop, _relay waits for the child (closing its stdout waits for the reader thread)
        self.assertLess(time.monotonic() - t0, 20)
        pid = int(Path(pid_file).read_text())
        self.assertTrue(wait_for(lambda: pid not in processes(), 5), "site_palette.py's stand-in is still running")


HOLD = """import sys, time
sys.path.insert(0, {scripts!r})
import browserlib
b = browserlib.session().browser if sys.argv[1] == "render" else browserlib.launch()[0]
print(b.proc.pid, flush=True)
time.sleep(120)
"""


@needs_browser
@posix_signals
class KilledWithItsGroup(unittest.TestCase):
    """The pipe-driven browser runs in its own session (a signal to our group does not cut close() short), yet it
    does not outlive us: when our whole process group is SIGKILLed, its pipe closes and it exits."""

    def test_no_browser_outlives_a_sigkill_to_the_group(self):
        for profile in ("site", "render"):
            with self.subTest(profile=profile):
                tmp = tempfile.mkdtemp(prefix="bi-t-", dir="/tmp" if os.path.isdir("/tmp") else None)
                self.addCleanup(shutil.rmtree, tmp, True)  # a SIGKILL leaves the folders (it cannot be caught)
                env = {k: v for k, v in os.environ.items() if k not in ("BRAND_IDENTITY_CDP", "BRAND_IDENTITY_SESSION")}
                env["TMPDIR"] = tmp
                proc = subprocess.Popen([sys.executable, "-c", HOLD.format(scripts=SCRIPTS), profile], env=env,
                                        stdout=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True,
                                        start_new_session=True)
                pid = int(proc.stdout.readline())
                self.addCleanup(lambda p=pid: p in processes() and os.kill(p, signal.SIGKILL))
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
                proc.stdout.close()
                self.assertTrue(wait_for(lambda p=pid: p not in processes(), 10), f"{profile} browser {pid} outlived us")


@needs_browser
@posix_signals
class Interrupt(unittest.TestCase):
    """Ctrl+C or SIGTERM during `brand.py build` (and while its site_palette.py child runs) leaves no browser, no
    child and no temp folder: SIGTERM exits 143."""

    def setUp(self):
        import bench_build
        self.tmp = tempfile.mkdtemp(prefix="bi-intr-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        # a short TMPDIR of our own: every temp folder of the build and of its browsers goes there
        self.tmpdir = tempfile.mkdtemp(prefix="bi-t-", dir="/tmp" if os.path.isdir("/tmp") else None)
        self.addCleanup(shutil.rmtree, self.tmpdir, True)
        cache = os.path.join(self.tmp, "xdg-cache")
        os.makedirs(cache)
        env = {k: v for k, v in os.environ.items() if k not in ("BRAND_IDENTITY_SESSION", "MAC_CHROMIUM_TMPDIR")}
        self.env = dict(env, XDG_CACHE_HOME=cache, TMPDIR=self.tmpdir, BRAND_IDENTITY_BROWSER=BROWSER)
        r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "brand.py"), "init", "Ferrow", "--sets", "1",
                            "--langs", "en", "--numbers"], cwd=self.tmp, env=self.env, capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.work = os.path.join(self.tmp, "brand-identity", "ferrow")
        with open(os.path.join(self.work, "sets.json"), "w", encoding="utf-8") as fh:
            json.dump(bench_build.offline_draft(1), fh)

    def with_site(self):
        path = os.path.join(self.work, "brief.json")
        with open(path, encoding="utf-8") as fh:
            brief = json.load(fh)
        brief["site"] = Path(SITE_FIXTURE).as_uri()
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(brief, fh, indent=2)

    def ours(self):
        """Processes whose command line names our TMPDIR (the browsers: --user-data-dir=<TMPDIR>/bi-...)."""
        return {pid: cmd for pid, (_pp, cmd) in processes().items() if self.tmpdir in cmd}

    def interrupt(self, sig, wait_for_site=False, before_cards=False, group=False, env=None, folders=True):
        """Signal `brand.py build` (with group=True: the build runs in its own session and the whole process group
        gets the signal, as systemd and tree-killing harnesses send it). (exit code, stderr)."""
        proc = subprocess.Popen([sys.executable, os.path.join(SCRIPTS, "brand.py"), "build", self.work],
                                env=dict(self.env, **(env or {})), stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, start_new_session=group)
        self.addCleanup(lambda: proc.poll() is None and proc.kill())
        seen = []
        if wait_for_site:
            def site_child():
                return [pid for pid, (pp, cmd) in processes().items() if pp == proc.pid and "site_palette.py" in cmd]
            seen = wait_for(site_child, 180)
            self.assertTrue(seen, "site_palette.py never started")
            self.addCleanup(lambda: [os.kill(p, signal.SIGKILL) for p in seen if p in processes()])
            self.assertTrue(wait_for(lambda: any(pp == seen[0] for pp, _c in processes().values()), 60),
                            "the site tool's browser never started")
        else:
            self.assertTrue(wait_for(self.ours, 180, step=0.02), "the build's browser never started")
        if before_cards:
            # card.html is written just before the card is drawn
            self.assertFalse(os.path.exists(os.path.join(self.work, "sets", "A", "card.html")),
                             "the browser started only when the cards were drawn")
        if group:
            os.killpg(proc.pid, sig)
        else:
            proc.send_signal(sig)
        try:
            _out, err = proc.communicate(timeout=60)
        except subprocess.TimeoutExpired:
            proc.kill()
            self.fail(f"brand.py build did not exit after {sig!r}")
        def clean():
            return (not self.ours() and not (folders and os.listdir(self.tmpdir))
                    and not set(seen) & set(processes()))
        self.assertTrue(wait_for(clean, 5), f"left behind: {self.ours()} {os.listdir(self.tmpdir)} "
                        f"{set(seen) & set(processes())}")
        return proc.returncode, err.decode("utf-8", "replace")

    def test_sigint_leaves_nothing(self):
        self.interrupt(signal.SIGINT)

    def test_sigterm_exits_143_and_leaves_nothing(self):
        code, err = self.interrupt(signal.SIGTERM)
        self.assertEqual(code, 143, err)

    def test_sigterm_while_the_browser_warms_up_exits_143_and_leaves_nothing(self):
        # the build's browser shows while its sets build (prestart): no card is drawn yet when the signal goes
        code, err = self.interrupt(signal.SIGTERM, before_cards=True)
        self.assertEqual(code, 143, err)

    def test_sigint_during_the_site_tool_leaves_nothing(self):
        self.with_site()
        self.interrupt(signal.SIGINT, wait_for_site=True)

    def test_sigterm_during_the_site_tool_exits_143_and_leaves_nothing(self):
        self.with_site()
        code, err = self.interrupt(signal.SIGTERM, wait_for_site=True)
        self.assertEqual(code, 143, err)

    def test_sigterm_to_the_group_during_the_site_tool_leaves_nothing(self):
        # the site child gets the group's SIGTERM and then its parent's: the second one must not cut its close
        self.with_site()
        code, err = self.interrupt(signal.SIGTERM, wait_for_site=True, group=True)
        self.assertEqual(code, 143, err)

    def test_sigint_to_the_group_during_the_site_tool_leaves_nothing(self):
        self.with_site()
        self.interrupt(signal.SIGINT, wait_for_site=True, group=True)

    def test_sigterm_to_the_group_over_the_websocket_leaves_no_browser(self):
        # the websocket transport (Windows'; on POSIX a diagnosis switch): a cut close would leave the browser itself
        # running. Its browser stays in our process group (nothing else would end it if we were killed), so the
        # group's SIGTERM reaches it too and a helper may still write its profile after close(): processes only
        self.with_site()
        code, err = self.interrupt(signal.SIGTERM, wait_for_site=True, group=True,
                                   env={"BRAND_IDENTITY_CDP": "websocket"}, folders=False)
        self.assertEqual(code, 143, err)


@needs_browser
class Crash(unittest.TestCase):
    """A page target that crashed (Inspector.targetCrashed) makes every pending or later call of that page raise
    TargetCrashed at once, not after the call's own time-out; the browser's other pages go on. The render path draws a
    crashed page a second time with the same browser, its session opened again once; in a batch the crash is the
    crashed page's job's error only."""

    def setUp(self):
        import render_png
        self.rp = render_png
        patcher = mock.patch.object(browserlib, "_DEAD", {})  # a start-up exit seen by an earlier test of this worker
        patcher.start()
        self.addCleanup(patcher.stop)
        self.tmp = tempfile.mkdtemp(prefix="bi-crash-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        browserlib.close_sessions()
        self.addCleanup(browserlib.close_sessions)
        env = {k: v for k, v in os.environ.items() if k not in ("BRAND_IDENTITY_SESSION", "BRAND_IDENTITY_BROWSER")}
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def site_browser(self):
        b, errors = browserlib.launch(BROWSER)
        self.assertIsNotNone(b, errors)
        self.addCleanup(b.close)
        return b

    def colour_doc(self, name, rgb):
        path = os.path.join(self.tmp, name)
        Path(path).write_text("<!doctype html><body style='margin:0;background:rgb(%d,%d,%d)'></body>" % rgb,
                              encoding="utf-8")
        return path

    def crash_first_pages(self, pages=1):
        """RenderSession.page wrapped: its first `pages` pages crash (Page.crash) before anything is drawn in them.
        Returns (the patch, [target id of each crashed page])."""
        real, crashed = browserlib.RenderSession.page, []

        @contextlib.contextmanager
        def page(s, *args, **kw):
            with real(s, *args, **kw) as p:
                if len(crashed) < pages:
                    crashed.append(p.target_id)
                    p.conn.send("Page.crash", session=p.session)
                yield p
        return mock.patch.object(browserlib.RenderSession, "page", page), crashed

    def test_crashed_target_raises_within_two_seconds(self):
        page = self.site_browser().new_page()
        crashed_at = []  # the clock starts when Chrome reports the crash: Page.crash itself took 4.3 s on a macOS runner
        page.conn.on("Inspector.targetCrashed", lambda _p, _s: crashed_at.append(time.monotonic()), page.session)
        page.conn.send("Page.crash", session=page.session)
        with self.assertRaises(browserlib.TargetCrashed):
            page.evaluate("() => 1")
        self.assertEqual(len(crashed_at), 1)
        self.assertLessEqual(time.monotonic() - crashed_at[0], 2)
        t0 = time.monotonic()
        with self.assertRaises(browserlib.TargetCrashed):  # every later call too, without waiting
            page.evaluate("() => 2")
        self.assertLess(time.monotonic() - t0, 0.5)

    def crash_during_set_up(self, crashed_at=None):
        """Connection.send wrapped: a page session's Page.enable is followed by Page.crash, and the rest of its set-up
        batch is sent only once Inspector.targetCrashed for that page has come in (the time it came is appended to
        `crashed_at`). Page.crash takes effect on its own schedule, not in the order of the session's calls: in one
        traced run the page answered all 16 later set-up calls first and crashed after set-up (Task 8b)."""
        real = browserlib.Connection.send

        def send(conn, method, params=None, session=None):
            mid = real(conn, method, params, session)
            if method == "Page.enable" and session:
                real(conn, "Page.crash", None, session)
                self.assertTrue(conn.wait(lambda: session in conn.crashed, 30), "Page.crash did not crash the page")
                if crashed_at is not None:
                    crashed_at.append(time.monotonic())
            return mid
        return mock.patch.object(browserlib.Connection, "send", send)

    def test_a_page_that_crashes_while_it_is_set_up_raises_within_two_seconds(self):
        # issue #8: the page target crashes during its set-up batch, before any navigation
        b = self.site_browser()
        crashed_at = []
        with self.crash_during_set_up(crashed_at):
            with self.assertRaises(browserlib.TargetCrashed):
                b.new_page()
        self.assertLessEqual(time.monotonic() - crashed_at[0], 2)
        self.assertEqual(b.new_page().evaluate("() => 1"), 1)  # the browser goes on

    def test_a_page_that_crashes_while_it_is_set_up_is_closed(self):
        b = self.site_browser()
        conn = b.main.conn

        def pages():
            return {t["targetId"] for t in conn.call("Target.getTargets")["targetInfos"] if t["type"] == "page"}
        before, mine, created = pages(), set(b.main.mine), set(b.created)
        with self.crash_during_set_up():
            with self.assertRaises(browserlib.TargetCrashed):
                b.new_page()
        self.assertEqual(pages(), before)  # its target and browser context are gone
        self.assertEqual(b.main.mine, mine)
        self.assertEqual(set(b.created), created)
        self.assertEqual(conn.crashed, set())

    def test_a_crash_event_that_comes_while_the_set_up_waits_stops_it(self):
        # the crash event is pumped by the set-up batch's own wait: once Page.enable's reply is in, the replies of the
        # page's later set-up calls are held back, the next poll brings the crash event alone (so later set-up calls
        # are still unanswered when it comes), and the held replies arrive after it; only the calls not answered yet
        # are given up
        b = self.site_browser()
        conn = b.main.conn
        real_send, real_poll, sent, later, held = conn.send, conn.ws.poll, [], set(), []

        def send(m, params=None, session=None):
            mid = real_send(m, params, session)
            if m == "Page.enable" and session and not sent:
                sent.append((mid, session))
            elif sent and session == sent[0][1]:
                later.add(mid)
            return mid

        def poll(timeout):
            if getattr(poll, "done", False):
                out, held[:] = held + list(real_poll(timeout)), []
                return out
            out = list(real_poll(timeout))
            if getattr(poll, "answered", False):
                held.extend(out)
                poll.done = True
                poll.unanswered = later - set(conn.replies)  # sent, no reply in yet
                return [json.dumps({"method": "Inspector.targetCrashed", "params": {}, "sessionId": sent[0][1]})]
            if sent and any(json.loads(raw).get("id") == sent[0][0] for raw in out):
                poll.answered = True
                held.extend(raw for raw in out if json.loads(raw).get("id") in later)
                out = [raw for raw in out if json.loads(raw).get("id") not in later]
            return out
        with mock.patch.object(conn, "send", send), mock.patch.object(conn.ws, "poll", poll):
            with self.assertRaises(browserlib.TargetCrashed):
                b.new_page()
        self.assertTrue(poll.done)
        self.assertTrue(poll.unanswered, "no set-up call after Page.enable was unanswered when the crash came")
        self.assertNotIn(sent[0][0], conn.abandoned)  # its reply was taken: nothing to give up
        self.assertEqual(b.new_page().evaluate("() => 1"), 1)

    def test_a_page_whose_set_up_fails_otherwise_is_closed(self):
        # not a crash: an error reply or a time-out in the set-up leaves no window and context behind either
        b = self.site_browser()
        conn = b.main.conn

        def pages():
            return {t["targetId"] for t in conn.call("Target.getTargets")["targetInfos"] if t["type"] == "page"}
        before, mine, created = pages(), set(b.main.mine), set(b.created)
        contexts = set(conn.call("Target.getBrowserContexts")["browserContextIds"])
        with mock.patch.object(browserlib.Page, "_initialize", side_effect=browserlib.CDPError("Page.enable: boom")):
            with self.assertRaises(browserlib.CDPError):
                b.new_page()
        self.assertEqual(pages(), before)
        self.assertEqual(set(conn.call("Target.getBrowserContexts")["browserContextIds"]), contexts)
        self.assertEqual(b.main.mine, mine)
        self.assertEqual(set(b.created), created)

    @contextlib.contextmanager
    def crash_event(self, page, method, with_reply=True):
        """The page's transport wrapped: Inspector.targetCrashed for the page arrives in the same poll as the reply to
        the next `method` call (after the reply), or, with_reply=False, in the first poll after that call is sent
        (before its reply). Yields the list that gets the call's id."""
        conn, ids, real_send, real_poll = page.conn, [], page.conn.send, page.conn.ws.poll
        event = json.dumps({"method": "Inspector.targetCrashed", "params": {}, "sessionId": page.session})

        def send(m, params=None, session=None):
            mid = real_send(m, params, session)
            if m == method and session == page.session and not ids:
                ids.append(mid)
            return mid

        def poll(timeout):
            out = list(real_poll(timeout))
            if ids and not getattr(poll, "done", False):
                if not with_reply or any(json.loads(raw).get("id") == ids[0] for raw in out):
                    poll.done = True
                    out.append(event)
            return out
        with mock.patch.object(conn, "send", send), mock.patch.object(conn.ws, "poll", poll):
            yield ids

    def test_a_reply_that_comes_with_the_crash_event_loses_to_it(self):
        page = self.site_browser().new_page()
        with self.crash_event(page, "Runtime.evaluate") as ids:
            with self.assertRaises(browserlib.TargetCrashed):
                page.evaluate("() => 1")
        self.assertEqual(len(ids), 1)
        self.assertNotIn(ids[0], page.conn.replies)

    def test_goto_whose_reply_comes_with_the_crash_event_raises_target_crashed(self):
        page = self.site_browser().new_page()
        with self.crash_event(page, "Page.navigate") as ids:
            with self.assertRaises(browserlib.TargetCrashed):
                page.goto("http://127.0.0.1:9/")  # a refused port: Page.navigate's reply has an errorText
        self.assertEqual(len(ids), 1)

    def test_the_reply_of_a_call_that_ended_in_a_crash_is_dropped(self):
        page = self.site_browser().new_page()
        with self.crash_event(page, "Runtime.evaluate", with_reply=False) as ids:
            with self.assertRaises(browserlib.TargetCrashed):
                page.evaluate("() => new Promise(r => setTimeout(() => r(1), 300))")
            page.conn.wait(lambda: ids[0] not in page.conn.abandoned, 5.0)  # wait for the reply to arrive and be dropped
        self.assertEqual(len(ids), 1)
        self.assertNotIn(ids[0], page.conn.replies)
        self.assertNotIn(ids[0], page.conn.abandoned)  # it arrived and was dropped

    def test_a_reopened_session_keeps_its_restart_budget(self):
        s = browserlib.session(BROWSER)
        s.restarted = True  # this browser already replaced one that died
        browserlib.reopen_session(s.executable)
        s2 = browserlib.session(BROWSER)
        self.assertIsNot(s2, s)
        self.assertTrue(s2.restarted)

    def test_other_pages_of_the_browser_keep_working(self):
        b = self.site_browser()
        crashed, other = b.new_page(), b.new_page()
        crashed.conn.send("Page.crash", session=crashed.session)
        with self.assertRaises(browserlib.TargetCrashed):
            crashed.evaluate("() => 1")
        self.assertEqual(other.evaluate("() => 1 + 1"), 2)
        crashed.close()
        self.assertEqual(b.new_page().evaluate("() => 3"), 3)

    def test_render_retries_a_crashed_page_with_the_same_browser(self):
        html = self.colour_doc("a.html", (200, 0, 0))
        out = os.path.join(self.tmp, "a.png")
        patch, crashed = self.crash_first_pages()
        n = len(browserlib.LAUNCHES)
        with patch:
            self.rp.render(html, out, 64, 48, probe=False, scale=1)
        self.assertEqual(len(crashed), 1)
        self.assertTrue(os.path.isfile(out))
        self.assertEqual(png_rows(out)[5][5], (200, 0, 0))
        self.assertEqual(len(browserlib.LAUNCHES) - n, 2)  # the session, then the same browser opened again once
        self.assertEqual(browserlib.LAUNCHES[-1], browserlib.LAUNCHES[-2])

    def test_screenshot_retries_a_crashed_page_with_the_same_browser(self):
        html = self.colour_doc("a.html", (0, 0, 200))
        out = os.path.join(self.tmp, "a.png")
        patch, crashed = self.crash_first_pages()
        n = len(browserlib.LAUNCHES)
        with patch:
            self.rp.screenshot_html(html, out, 64, 48)
        self.assertEqual(len(crashed), 1)
        self.assertEqual(png_rows(out)[5][5], (0, 0, 200))
        self.assertEqual(len(browserlib.LAUNCHES) - n, 2)
        self.assertEqual(browserlib.LAUNCHES[-1], browserlib.LAUNCHES[-2])

    def test_a_screenshot_whose_renderer_goes_away_while_it_is_captured_is_drawn_again_by_a_fresh_browser(self):
        html = self.colour_doc("a.html", (0, 120, 0))
        out = os.path.join(self.tmp, "a.png")
        patch, sessions = crash_with_capture()
        n = len(browserlib.LAUNCHES)
        with patch:
            self.rp.screenshot_many([dict(html_path=html, png_path=out, width=64, height=48)])
        self.assertEqual(len(sessions), 1)
        self.assertEqual(png_rows(out)[5][5], (0, 120, 0))
        self.assertEqual(len(browserlib.LAUNCHES) - n, 2)  # TargetCrashed: the session's browser opened again once
        self.assertEqual(browserlib.LAUNCHES[-1], browserlib.LAUNCHES[-2])

    def test_a_crashed_page_in_a_batch_fails_only_its_own_job(self):
        colours = [(200, 0, 0), (0, 150, 0), (0, 0, 200)]
        jobs = [dict(html=self.colour_doc(f"p{i}.html", rgb), out=os.path.join(self.tmp, f"p{i}.png"), width=64,
                     height=48, probe=False, scale=1) for i, rgb in enumerate(colours)]
        real, first = self.rp._draw_batch, []

        def spy(items):
            got, used = real(items)
            first.append(got)
            return got, used
        patch, crashed = self.crash_first_pages()
        n = len(browserlib.LAUNCHES)
        with patch, mock.patch.object(self.rp, "_draw_batch", spy):
            res = self.rp.render_many(jobs)
        self.assertEqual(len(crashed), 1)
        self.assertIsInstance(first[0][0], browserlib.TargetCrashed)  # the first page opened is job 0's
        self.assertEqual([type(first[0][i]) for i in (1, 2)], [dict, dict])
        self.assertEqual(len(first), 2)  # job 0 alone, a second time
        for r, rgb in zip(res, colours):
            self.assertIsInstance(r, dict, r)
            self.assertEqual(png_rows(r["png"])[5][5], rgb)
        self.assertEqual(len(browserlib.LAUNCHES) - n, 2)
        self.assertEqual(browserlib.LAUNCHES[-1], browserlib.LAUNCHES[-2])


def crash_with_capture():
    """Connection.send wrapped: the first Page.captureScreenshot goes right after a Page.crash on its session, so the
    page's renderer goes away while the capture is pending (what Task 8 measured, in either order: the browser
    answers 'Unable to capture screenshot', then Inspector.targetCrashed). Returns (the patch, [its session])."""
    real, sessions = browserlib.Connection.send, []

    def send(conn, method, params=None, session=None):
        if method == "Page.captureScreenshot" and session and not sessions:
            sessions.append(session)
            real(conn, "Page.crash", None, session)
        return real(conn, method, params, session)
    return mock.patch.object(browserlib.Connection, "send", send), sessions


@needs_browser
class CaptureRetry(unittest.TestCase):
    """Page.screenshot on a real site page when Page.captureScreenshot fails (seam 11). 'Unable to capture
    screenshot' (injected by wrapping the protocol call) is retried once with a note on stderr; a second one is a
    CDPError that names the target's state. A capture whose page's renderer goes away meanwhile (a real Page.crash)
    is TargetCrashed, not retried, so the site command's crash retry takes it."""

    def setUp(self):
        b, errors = browserlib.launch(BROWSER)
        self.assertIsNotNone(b, errors)
        self.addCleanup(b.close)
        self.page = b.new_page(viewport=(320, 200))
        self.page.goto(Path(SITE_FIXTURE).as_uri())
        self.tmp = tempfile.mkdtemp(prefix="bi-capture-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def failing(self, times):
        """Connection.call wrapped: the first `times` Page.captureScreenshot calls get the browser's error.
        Returns (the patch, [params of every Page.captureScreenshot call])."""
        real, calls = browserlib.Connection.call, []

        def call(conn, method, params=None, session=None, timeout=60):
            if method == "Page.captureScreenshot":
                calls.append(params)
                if len(calls) <= times:
                    raise browserlib.CDPError("Page.captureScreenshot: Unable to capture screenshot")
            return real(conn, method, params, session, timeout)
        return mock.patch.object(browserlib.Connection, "call", call), calls

    def test_one_failure_is_retried_once_with_a_note(self):
        out = os.path.join(self.tmp, "a.png")
        patch, calls = self.failing(1)
        err = io.StringIO()
        with patch, contextlib.redirect_stderr(err):
            data = self.page.screenshot(out)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0], calls[1])  # the same call again
        self.assertTrue(data.startswith(b"\x89PNG"))
        self.assertEqual(Path(out).read_bytes(), data)
        self.assertEqual(err.getvalue(), "note: the browser could not capture a screenshot; retried once\n")

    def test_a_second_failure_is_a_cdp_error_with_the_target_state(self):
        out = os.path.join(self.tmp, "a.png")
        patch, calls = self.failing(2)
        err = io.StringIO()
        with patch, contextlib.redirect_stderr(err), self.assertRaises(browserlib.CDPError) as cm:
            self.page.screenshot(out, full_page=True)
        self.assertNotIsInstance(cm.exception, browserlib.TargetCrashed)
        self.assertEqual(len(calls), 2)
        msg = str(cm.exception)
        self.assertIn("Unable to capture screenshot", msg)
        self.assertIn("identity-site.html", msg)
        self.assertIn("visibility visible", msg)
        self.assertIn("clip", msg)
        self.assertFalse(os.path.exists(out))
        self.assertEqual(err.getvalue(), "note: the browser could not capture a screenshot; retried once\n")

    def test_a_capture_whose_renderer_goes_away_is_target_crashed_without_a_retry(self):
        patch, sessions = crash_with_capture()
        err = io.StringIO()
        crashed_at = []  # the clock starts when Chrome reports the crash, not at Page.crash (seconds on CI runners)
        self.page.conn.on("Inspector.targetCrashed", lambda _p, _s: crashed_at.append(time.monotonic()),
                          self.page.session)
        with patch, contextlib.redirect_stderr(err), self.assertRaises(browserlib.TargetCrashed):
            self.page.screenshot(os.path.join(self.tmp, "a.png"))
        self.assertEqual(len(crashed_at), 1)
        self.assertLessEqual(time.monotonic() - crashed_at[0], 2)
        self.assertEqual(sessions, [self.page.session])
        self.assertEqual(err.getvalue(), "")


class _FakeClock:
    """Monotonic clock driven by _ScriptedTransport.poll so CrashAfter never depends on OS scheduling."""

    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def advance(self, to):
        if to > self.now:
            self.now = to


class _ScriptedTransport:
    """A transport whose replies come from answer(message) -> [(delay in s, message dict)], each arriving `delay`
    seconds after the call was sent."""

    def __init__(self, answer, clock=None):
        self.answer, self.due, self.closed = answer, [], False
        self.clock = clock

    def send(self, raw):
        now = self.clock() if self.clock is not None else time.monotonic()
        self.due += [(now + d, json.dumps(m)) for d, m in self.answer(json.loads(raw))]

    def poll(self, timeout):
        if self.clock is not None:
            end = self.clock() + max(0.0, timeout)
            ready = sorted(x for x in self.due if x[0] <= self.clock())
            if not ready:
                earliest = min((t for t, _ in self.due if t <= end), default=None)
                self.clock.advance(earliest if earliest is not None else end)
                ready = sorted(x for x in self.due if x[0] <= self.clock())
            self.due = [x for x in self.due if x[0] > self.clock()]
            return [raw for _t, raw in ready]
        end = time.monotonic() + timeout
        while True:
            now = time.monotonic()
            ready = sorted(x for x in self.due if x[0] <= now)
            if ready or now >= end:
                self.due = [x for x in self.due if x[0] > now]
                return [raw for _t, raw in ready]
            time.sleep(min(0.01, end - now))


class CrashAfter(unittest.TestCase):
    """Connection.call on an error reply: only 'Unable to capture screenshot' waits (CRASH_AFTER_CAPTURE) for the
    page's crash event; without one it is a CDPError, and any other error reply raises at once."""

    def setUp(self):
        self.clock = _FakeClock()
        patcher = mock.patch.object(browserlib.time, "monotonic", self.clock)
        patcher.start()
        self.addCleanup(patcher.stop)

    def conn(self, error, crash_after=None):
        def answer(msg):
            out = [(0.0, {"id": msg["id"], "error": {"message": error}})]
            if crash_after is not None:
                out.append((crash_after, {"method": "Inspector.targetCrashed", "params": {}, "sessionId": "S"}))
            return out
        conn = browserlib.Connection(_ScriptedTransport(answer, clock=self.clock))
        conn.on("Inspector.targetCrashed", lambda _p, s: conn.crashed.add(s), "S")
        return conn

    def test_an_unable_reply_without_a_crash_is_a_cdp_error_after_the_wait(self):
        conn = self.conn(browserlib.UNABLE_TO_CAPTURE)
        t0 = self.clock()
        with self.assertRaises(browserlib.CDPError) as cm:
            conn.call("Page.captureScreenshot", {}, "S", 10)
        took = self.clock() - t0
        self.assertNotIsInstance(cm.exception, browserlib.TargetCrashed)
        self.assertGreaterEqual(took, browserlib.CRASH_AFTER_CAPTURE - 0.05)
        self.assertLess(took, browserlib.CRASH_AFTER_CAPTURE + 1)

    def test_an_unable_reply_followed_by_the_crash_is_target_crashed(self):
        conn = self.conn(browserlib.UNABLE_TO_CAPTURE, crash_after=0.05)
        with self.assertRaises(browserlib.TargetCrashed):
            conn.call("Page.captureScreenshot", {}, "S", 10)

    def test_another_error_reply_does_not_wait(self):
        conn = self.conn("Cannot find context with specified id", crash_after=0.5)
        t0 = self.clock()
        with self.assertRaises(browserlib.CDPError) as cm:
            conn.call("Runtime.evaluate", {}, "S", 10)
        self.assertLess(self.clock() - t0, 0.3)
        self.assertNotIsInstance(cm.exception, browserlib.TargetCrashed)

    def test_a_crash_after_the_wait_is_a_retry_then_target_crashed(self):
        # Page._capture: the first 'Unable' reply waits CRASH_AFTER_CAPTURE, no crash comes: a note and one retry;
        # the crash has come by then, so the retry is TargetCrashed (the site command's crash retry takes it)
        conn = self.conn(browserlib.UNABLE_TO_CAPTURE, crash_after=browserlib.CRASH_AFTER_CAPTURE + 0.3)
        page = mock.Mock(conn=conn, session="S")
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(browserlib.TargetCrashed):
            browserlib.Page._capture(page, {"x": 0, "y": 0, "width": 8, "height": 8, "scale": 1}, False)
        self.assertIn("retried once", err.getvalue())


@posix_only
class Teardown(unittest.TestCase):
    """A broken DevTools pipe is a CDPError on read as on write; a close cut short while it stops the browser keeps
    the process handle, so the next close (atexit) still stops it."""

    def test_a_pipe_read_error_is_a_cdp_error_and_closes_the_transport(self):
        r, w = os.pipe()
        r2, w2 = os.pipe()
        t = browserlib.PipeTransport(r, w2)
        self.addCleanup(t.close)
        self.addCleanup(os.close, w)
        self.addCleanup(os.close, r2)
        os.write(w, b"{}")
        with mock.patch.object(browserlib.os, "read", side_effect=OSError(5, "Input/output error")):
            with self.assertRaises(browserlib.CDPError):
                t.poll(1)
        self.assertTrue(t.closed)

    def test_a_closed_pipe_is_a_cdp_error_on_send_and_poll(self):
        # a RenderSession closed after its lock wait ran out while another thread still draws
        r, w = os.pipe()
        r2, w2 = os.pipe()
        self.addCleanup(os.close, w)
        self.addCleanup(os.close, r2)
        t = browserlib.PipeTransport(r, w2)
        t.close()
        for call in (lambda: t.send("{}"), lambda: t.poll(0.1)):
            with self.assertRaises(browserlib.CDPError) as cm:
                call()
            self.assertIn("DevTools pipe closed", str(cm.exception))

    def test_an_interrupted_shutdown_keeps_the_process_for_the_next_close(self):
        proc = subprocess.Popen(["sleep", "60"], stdin=subprocess.DEVNULL)
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)
        b = browserlib.Browser.__new__(browserlib.Browser)
        b.main, b.clients, b._transport, b.proc, b.socket_dir = None, [], None, proc, None
        b._tmp = tempfile.mkdtemp(prefix="bi-shutdown-test-")
        real_wait, calls = proc.wait, []

        def wait(timeout=None):
            calls.append(timeout)
            if len(calls) == 1:
                raise KeyboardInterrupt  # a second Ctrl+C while the browser is being stopped
            return real_wait(timeout)
        with mock.patch.object(proc, "wait", wait):
            with self.assertRaises(KeyboardInterrupt):
                b.close()
            self.assertIs(b.proc, proc)
            b.close()
        self.assertIsNotNone(proc.poll())
        self.assertIsNone(b.proc)
        self.assertFalse(os.path.exists(b._tmp))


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
