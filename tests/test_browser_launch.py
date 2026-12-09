"""Browser start-up shared by render_png.py and browserlib.py: the --no-sandbox fallback, proxy-free localhost DevTools
calls, no --remote-allow-origins, the real start in `brand.py check`, no orphaned browser when site_palette.py is
interrupted, the fallback inside the candidate list, the browser's own short socket folder and `check` reporting every
candidate it tried. Most of it needs a Chromium-based browser and is skipped without one.
"""
import base64
import json
import os
import shutil
import socket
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
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import browserlib  # noqa: E402
import render_png as rp  # noqa: E402
from test_site_tools import make_set  # noqa: E402

BROWSER = rp.find_browser()
needs_browser = unittest.skipUnless(BROWSER, "no Chromium-based browser found")
posix_only = unittest.skipIf(os.name == "nt", "the fake browser is a shell script")
linux_only = unittest.skipUnless(sys.platform.startswith("linux"), "Chrome's locale from LANG is Linux only")

BRAND = os.path.join(SCRIPTS, "brand.py")
PAGE = "<!doctype html><html><body style='margin:0;background:#c2410c'></body></html>"
SANDBOX_MSG = "[1:1:ERROR:zygote_host_impl_linux.cc(129)] No usable sandbox! you can try using --no-sandbox."
SOCKET_BAN = ("[1:1:ERROR:process_singleton_posix.cc(1051)] process_singleton_posix.cc: socket() failed: "
              "Operation not permitted (1)")


class _Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bi-launch-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.html = os.path.join(self.tmp, "page.html")
        Path(self.html).write_text(PAGE, encoding="utf-8")

    def fake(self, name, body):
        """A shell script standing in for the browser; it logs every command line to <name>.args."""
        path = os.path.join(self.tmp, name)
        Path(path).write_text("#!/bin/sh\n" f'printf "%s\\n" "$*" >> "{path}.args"\n' + body, encoding="utf-8")
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
        return path

    def no_sandbox_fake(self):
        """Exits 1 like Chromium in a container without user namespaces unless --no-sandbox is given; then runs the
        real browser (exec keeps the DevTools pipe fds 3 and 4)."""
        return self.fake("nosandbox-chrome", 'for a in "$@"; do\n'
                         f'  if [ "$a" = "--no-sandbox" ]; then exec "{BROWSER}" "$@"; fi\n'
                         f'done\necho "{SANDBOX_MSG}" >&2\nexit 1\n')

    def calls(self, fake):
        return Path(fake + ".args").read_text(encoding="utf-8").splitlines()


@needs_browser
@posix_only
class SandboxFallback(_Tmp):
    """A browser that cannot start with its sandbox is started again with --no-sandbox, once."""

    def test_render_png_retries_without_sandbox(self):
        fake = self.no_sandbox_fake()
        out = os.path.join(self.tmp, "page.png")
        rp.screenshot_html(self.html, out, 64, 48, browser=fake, timeout=30)
        self.assertEqual(rp.png_size(out), (64, 48))
        calls = self.calls(fake)
        self.assertNotIn("--no-sandbox", calls[0].split(), "the first start keeps the sandbox")
        self.assertIn("--no-sandbox", calls[1].split())

    def test_render_probe_retries_without_sandbox(self):
        fake = self.no_sandbox_fake()
        r = rp.render(self.html, os.path.join(self.tmp, "probe.png"), 64, 48, probe=False, scale=1, browser=fake,
                      timeout=30)
        self.assertTrue(os.path.isfile(r["png"]))

    def test_browserlib_pipe_retries_without_sandbox(self):
        fake = self.no_sandbox_fake()
        b = browserlib.Browser(fake, timeout=30, pipe=True)
        try:
            self.assertTrue(b.no_sandbox)
            self.assertIn("Chrome", b.version)
        finally:
            b.close()
        self.assertNotIn("--no-sandbox", self.calls(fake)[0].split())

    def test_browserlib_websocket_retries_without_sandbox(self):
        fake = self.no_sandbox_fake()
        b = browserlib.Browser(fake, timeout=30, pipe=False)
        try:
            self.assertTrue(b.no_sandbox)
        finally:
            b.close()

    def test_check_reports_no_sandbox(self):
        r = rp.launch_check(self.no_sandbox_fake(), timeout=30)
        self.assertTrue(r["ok"], r)
        self.assertTrue(r["no_sandbox"])

    def test_browser_that_never_starts(self):
        fake = self.fake("dead-chrome", f'echo "{SANDBOX_MSG}" >&2\nexit 1\n')
        r = rp.launch_check(fake, timeout=10)
        self.assertFalse(r["ok"])
        self.assertIn("No usable sandbox", r["error"])
        self.assertIn("with --no-sandbox", r["error"])
        self.assertEqual(len(self.calls(fake)), 2, "one retry, not more")
        b, errors = browserlib.launch(fake)
        self.assertIsNone(b)
        self.assertIn("exited during start-up", errors[0])

    def test_sandbox_kept_when_it_works(self):
        fake = self.fake("ok-chrome", f'exec "{BROWSER}" "$@"\n')
        r = rp.launch_check(fake, timeout=30)
        self.assertTrue(r["ok"], r)
        if os.geteuid() != 0 and not rp.launch_check(BROWSER, timeout=30)["no_sandbox"]:
            self.assertFalse(r["no_sandbox"])
            self.assertTrue(all("--no-sandbox" not in c.split() for c in self.calls(fake)))


@needs_browser
class NoProxyForLocalhost(_Tmp):
    """A proxy in the environment (or the Windows registry) must not catch the 127.0.0.1 DevTools requests."""

    def setUp(self):
        super().setUp()
        env = {k: v for k, v in os.environ.items() if k.lower() not in ("no_proxy", "http_proxy", "all_proxy")}
        env.update(HTTP_PROXY="http://127.0.0.1:9", http_proxy="http://127.0.0.1:9")
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_render_png_behind_proxy(self):
        out = os.path.join(self.tmp, "page.png")
        rp.screenshot_html(self.html, out, 64, 48, browser=BROWSER, timeout=20)
        self.assertEqual(rp.png_size(out), (64, 48))

    def test_browserlib_websocket_behind_proxy(self):
        b = browserlib.Browser(BROWSER, timeout=20, pipe=False)
        try:
            self.assertTrue(b.version)
        finally:
            b.close()


@needs_browser
class NoRemoteAllowOrigins(_Tmp):
    """Without --remote-allow-origins a web page origin cannot open the DevTools socket; our client sends no Origin."""

    @staticmethod
    def handshake(ws_url, origin):
        host, rest = ws_url[len("ws://"):].split("/", 1)
        h, port = host.rsplit(":", 1)
        with socket.create_connection((h, int(port)), timeout=10) as s:
            key = base64.b64encode(os.urandom(16)).decode()
            s.sendall((f"GET /{rest} HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                       f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\nOrigin: {origin}\r\n\r\n").encode())
            return s.recv(256).split(b"\r\n", 1)[0].decode("latin-1")

    def test_browserlib_websocket_refuses_web_origins(self):
        b = browserlib.Browser(BROWSER, timeout=30, pipe=False)
        try:
            page = b.new_page(viewport=(64, 48))  # our own client works without the flag
            self.assertEqual(page.evaluate("() => 1 + 1"), 2)
            status = self.handshake(b.ws_url, "https://evil.example")
            self.assertNotIn(" 101 ", status, "a web origin must not get a DevTools socket")
        finally:
            b.close()

    def test_render_profile_refuses_web_origins(self):
        b = browserlib.Browser(BROWSER, timeout=30, pipe=False, profile="render")
        try:
            page = b.new_page(viewport=(64, 48), plain=True)
            self.assertEqual(page.eval("1 + 1"), 2)
            self.assertNotIn(" 101 ", self.handshake(b.ws_url, "https://evil.example"))
        finally:
            b.close()


@needs_browser
class SitePaletteCleanup(_Tmp):
    """An interrupt (Ctrl+C) in site_palette.py still closes the browser it started."""

    def test_keyboard_interrupt_closes_browser(self):
        import site_palette as M
        started = []
        real_launch = browserlib.launch

        def launch(*a, **kw):
            b, errors = real_launch(*a, **kw)
            started.append(b)
            return b, errors

        def interrupted(*_a, **_kw):
            raise KeyboardInterrupt

        with mock.patch.object(browserlib, "launch", launch), mock.patch.object(M, "cmd_extract", interrupted):
            with self.assertRaises(KeyboardInterrupt):
                M.main(["extract", Path(self.html).as_uri(), "--out", os.path.join(self.tmp, "out")])
        self.assertTrue(started and started[0])
        b = started[0]
        self.assertIsNone(b.proc, "the browser was not closed")
        self.assertFalse(os.path.exists(b._tmp))


@needs_browser
class CheckStartsTheBrowser(unittest.TestCase):
    def test_check_line(self):
        env = dict(os.environ, BRAND_IDENTITY_BROWSER=BROWSER)
        r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "brand.py"), "check"], capture_output=True,
                           text=True, encoding="utf-8", env=env, stdin=subprocess.DEVNULL, timeout=120)
        line = next((ln for ln in r.stdout.splitlines() if "browser" in ln), "")
        self.assertRegex(line, r"^\[ok\] browser: .* \(started in [0-9.]+ s", r.stdout + r.stderr)

    def test_check_line_when_the_browser_cannot_start(self):
        if os.name == "nt":
            self.skipTest("the fake browser is a shell script")
        with tempfile.TemporaryDirectory() as tmp:
            fake = os.path.join(tmp, "chrome")
            Path(fake).write_text("#!/bin/sh\necho broken >&2\nexit 3\n", encoding="utf-8")
            os.chmod(fake, 0o755)
            env = dict(os.environ, BRAND_IDENTITY_BROWSER=fake)
            r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "brand.py"), "check"], capture_output=True,
                               text=True, encoding="utf-8", env=env, stdin=subprocess.DEVNULL, timeout=120)
        self.assertEqual(r.returncode, 1)
        self.assertIn(f"[--] browser: {fake} does not start", r.stdout)
        self.assertIn("BRAND_IDENTITY_BROWSER", r.stdout)


class _Start(_Tmp):
    """A clean start-up state per test: no browser variables, no candidate counted dead by an earlier test, no render
    session left by an earlier test (closed again after this one)."""

    def setUp(self):
        super().setUp()
        browserlib.close_sessions()
        patcher = mock.patch.object(browserlib, "_DEAD", {})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(browserlib.close_sessions)

    def env(self, **values):
        env = {k: v for k, v in os.environ.items() if k not in ("BRAND_IDENTITY_BROWSER", "CHROMIUM_PATH")}
        env.update(values)
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        return env

    def pin(self, *browsers):
        return self.env(BRAND_IDENTITY_BROWSER=os.pathsep.join(browsers))

    def dead(self, name="dead-chrome", line="broken"):
        """Exits during start-up, with and without the sandbox (a library missing, a socket ban, ...)."""
        return self.fake(name, f'echo "{line}" >&2\nexit 3\n')

    def long_dir(self, size=91):
        """A folder whose absolute path is at least `size` bytes long (exactly, when the temp folder is short enough),
        with spaces and Turkish letters in it: too long for the browser's socket whatever the temp base (CI runs from
        tools/hard_path.py's long path)."""
        stem = os.path.join(self.tmp, "uzun klasör çğış ")
        pad = max(1, size - len(os.fsencode(stem)))
        path = stem + "x" * pad
        self.assertGreaterEqual(len(os.fsencode(path)), size)
        os.makedirs(path)
        return path


@needs_browser
@posix_only
class Fallback(_Start):
    """A candidate that does not start hands over to the next one in the same list; a pinned list never falls back to
    discovery; a candidate that exited during start-up is not started again in this process, a slow one is."""

    def test_dead_candidate_in_the_list_second_starts(self):
        dead = self.dead()
        env = self.pin(dead, BROWSER)
        b, errors = browserlib.launch()
        try:
            self.assertIsNotNone(b, errors)
            self.assertEqual(b.executable, BROWSER)
        finally:
            if b:
                b.close()
        self.assertEqual(len(errors), 1, errors)
        self.assertIn(dead, errors[0])
        out = os.path.join(self.tmp, "page.png")
        r = rp.render(self.html, out, 64, 48, probe=False, scale=1, timeout=30)
        self.assertEqual(r["browser"], BROWSER)
        self.assertEqual(rp.png_size(out), (64, 48))
        work = os.path.join(self.tmp, "work")
        make_set(work)
        p = subprocess.run([sys.executable, BRAND, "site", "apply", work, "mock"], capture_output=True, text=True,
                           encoding="utf-8", env=env, stdin=subprocess.DEVNULL, timeout=600)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        with open(os.path.join(work, "site", "apply.json"), encoding="utf-8") as fh:
            shots = json.load(fh)["sets"]["A"]["shots"]
        self.assertTrue(shots)
        for rel in shots.values():
            self.assertTrue(os.path.isfile(os.path.join(work, rel)), rel)

    @unittest.skipUnless(sys.platform.startswith("linux"), "PATH and the Playwright cache layout of Linux")
    def test_discovery_falls_through(self):
        bin_dir = os.path.join(self.tmp, "bin")
        os.makedirs(bin_dir)
        os.makedirs(os.path.join(self.tmp, "xdg"))
        dead = self.fake(os.path.join("bin", "google-chrome"), "exit 3\n")
        real = self.fake(os.path.join("bin", "chromium"), f'PATH="{os.environ["PATH"]}" exec "{BROWSER}" "$@"\n')
        self.env(PATH=bin_dir, PLAYWRIGHT_BROWSERS_PATH=os.path.join(self.tmp, "pw"),
                 XDG_CACHE_HOME=os.path.join(self.tmp, "xdg"))
        self.assertEqual(browserlib.candidates(), [dead, real])
        b, errors = browserlib.launch()
        try:
            self.assertIsNotNone(b, errors)
            self.assertEqual(b.executable, real)
        finally:
            if b:
                b.close()
        self.assertEqual(len(errors), 1, errors)
        self.assertIn(dead, errors[0])

    def test_single_pinned_browser_has_no_fallback(self):
        dead = self.dead()
        self.pin(dead)
        b, errors = browserlib.launch()
        self.assertIsNone(b)
        self.assertEqual(len(errors), 1, errors)
        self.assertIn(dead, errors[0])

    def test_dead_candidate_is_tried_once_per_process(self):
        dead = self.dead()
        self.pin(dead, BROWSER)
        for name in ("one.png", "two.png"):
            r = rp.render(self.html, os.path.join(self.tmp, name), 64, 48, probe=False, scale=1, timeout=30)
            self.assertEqual(r["browser"], BROWSER)
            browserlib.close_sessions()  # the next render reads the candidate list again
        calls = self.calls(dead)
        self.assertEqual(len(calls), 2, calls)
        self.assertIn("--no-sandbox", calls[1].split())

    def test_timed_out_candidate_is_tried_again(self):
        slow = self.fake("slow-chrome", "exec sleep 30\n")
        self.pin(slow)
        for n in (1, 2):
            b, errors = browserlib.launch(timeout=1)
            self.assertIsNone(b)
            self.assertEqual(len(errors), 1, errors)
            self.assertEqual(len(self.calls(slow)), n)

    def test_explicit_executable_has_no_fallback(self):
        dead = self.dead()
        self.pin(dead, BROWSER)
        b, errors = browserlib.launch(dead)
        self.assertIsNone(b)
        self.assertEqual(len(errors), 1, errors)
        self.assertIn(dead, errors[0])


@posix_only
class SocketPath(_Start):
    """The browser's TMPDIR is a short folder of our own (its SingletonSocket must fit the 104-byte socket path of
    macOS), made per start and removed with the browser."""

    def private_tmpdir(self, path):
        patcher = mock.patch.object(tempfile, "tempdir", path)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.env(TMPDIR=path)

    @needs_browser
    def test_long_tmpdir_with_spaces_and_non_ascii_starts(self):
        long = self.long_dir(91)
        self.private_tmpdir(long)
        r = rp.launch_check()
        self.assertTrue(r["ok"], r)
        out = os.path.join(long, "page.png")
        rp.render(self.html, out, 64, 48, probe=False, scale=1, timeout=30)
        self.assertEqual(rp.png_size(out), (64, 48))
        browserlib.close_sessions()  # the end of a command: the session's profile goes with it
        b, errors = browserlib.launch()
        self.assertIsNotNone(b, errors)
        sock, profile = b.socket_dir, b._tmp
        try:
            self.assertFalse(sock.startswith(long), sock)
            self.assertTrue(os.path.isdir(sock))
        finally:
            b.close()
        self.assertFalse(os.path.exists(sock))
        self.assertFalse(os.path.exists(profile))
        self.assertEqual([n for n in os.listdir(long) if n.startswith("bi-")], [])

    @needs_browser
    def test_socket_dir_is_ours_and_removed(self):
        short = tempfile.mkdtemp(prefix="bi-t-", dir="/tmp")
        self.addCleanup(shutil.rmtree, short, True)
        self.private_tmpdir(short)
        b, errors = browserlib.launch()
        self.assertIsNotNone(b, errors)
        try:
            self.assertEqual(os.path.dirname(b.socket_dir), short)
            self.assertTrue(os.path.basename(b.socket_dir).startswith("bi-sock-"))
        finally:
            b.close()
        self.assertEqual(os.listdir(short), [])

    def short_dir(self, size):
        """A new folder in /tmp whose path is `size` bytes long."""
        stem = tempfile.mkdtemp(prefix="bi-b-", dir="/tmp")
        self.addCleanup(shutil.rmtree, stem, True)
        path = os.path.join(stem, "y" * (size - len(stem) - 1))
        os.makedirs(path)
        self.assertEqual(len(os.fsencode(path)), size)
        return path

    def test_budget_uses_the_longest_prefix(self):
        # base + /bi-sock-XXXXXXXX + /<prefix>XXXXXX + /SingletonSocket within 103 bytes: Chrome's prefix
        # (com.google.Chrome.) fits up to a 45-byte base, Chromium's and Brave's (org.chromium.Chromium.) up to 41
        fits = self.short_dir(41)
        self.assertEqual(browserlib.socket_base(fits), fits)
        chrome_only = self.short_dir(43)
        base = browserlib.socket_base(chrome_only)
        self.assertNotEqual(base, chrome_only)
        self.assertIsNotNone(base)

    @unittest.skipIf(os.name != "nt" and os.geteuid() == 0, "root writes anywhere")
    def test_base_must_be_writable(self):
        locked = self.short_dir(30)
        os.chmod(locked, 0o500)
        self.addCleanup(os.chmod, locked, 0o700)
        base = browserlib.socket_base(locked)
        self.assertNotEqual(base, locked)
        self.assertIsNotNone(base)

    def test_no_base_fits_is_reported_by_check(self):
        import brand
        long = self.long_dir(91)
        self.private_tmpdir(long)
        self.pin(self.dead())
        for name, value in (("SOCKET_BASES", (long,)), ("_user_cache", lambda: long)):
            patcher = mock.patch.object(browserlib, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.assertIsNone(browserlib.socket_base())
        line, r = brand._browser_line()
        self.assertFalse(r["ok"])
        self.assertIn(f"No directory is short enough for the browser's socket (tried {long}); set TMPDIR to a short "
                      "writable path.", line)


@posix_only
class Check(_Start):
    """`brand.py check` starts the candidates in order and reports every one it tried."""

    def check(self, *argv, env):
        return subprocess.run([sys.executable, BRAND, "check", *argv], capture_output=True, text=True,
                              encoding="utf-8", env=env, stdin=subprocess.DEVNULL, timeout=300)

    @needs_browser
    def test_every_candidate_tried_is_reported(self):
        one, two = self.dead("one-chrome"), self.dead("two-chrome")
        env = self.pin(one, two, BROWSER)
        r = self.check("--json", env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        data = json.loads(r.stdout)
        self.assertTrue(data["browser"]["ok"])
        self.assertEqual(data["browser"]["browser"], BROWSER)
        tried = data["browser"]["tried"]
        self.assertEqual([t["browser"] for t in tried], [one, two, BROWSER])
        self.assertEqual([t["ok"] for t in tried], [False, False, True])
        self.assertIn("broken", tried[0]["error"])
        self.assertIsNone(tried[2]["error"])
        lines = [ln for ln in r.stderr.splitlines() if ln.startswith("[") and "browser" in ln]
        self.assertEqual([ln[:4] for ln in lines], ["[--]", "[--]", "[ok]"], r.stderr)
        self.assertIn(f"[--] browser: {one} does not start: ", lines[0])
        self.assertIn(f"[--] browser: {two} does not start: ", lines[1])

    def test_socket_ban_names_the_headless_shell(self):
        env = self.pin(self.dead("one-chrome", SOCKET_BAN), self.dead("two-chrome", SOCKET_BAN))
        r = self.check(env=env)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("This environment forbids the Unix socket Chrome needs. A Chromium headless shell starts "
                      "without it: set BRAND_IDENTITY_BROWSER to one (Playwright installs it as "
                      "chromium_headless_shell).", r.stdout)


@posix_only
class RenderProfile(_Start):
    """The render path draws through browserlib: the render profile keeps today's render_png command line, its pages
    are plain (only the device metrics emulated), and render_png keeps no DevTools client of its own."""

    def test_render_command_line_keeps_todays_flags(self):
        render, site = self.dead("render-chrome"), self.dead("site-chrome")
        b, _ = browserlib.launch(render, profile="render")
        self.assertIsNone(b)
        b, _ = browserlib.launch(site, profile="site")
        self.assertIsNone(b)
        args = self.calls(render)[0].split()
        for flag in ("--use-angle=swiftshader", "--allow-file-access-from-files", "--headless=new"):
            self.assertIn(flag, args)
        self.assertNotIn("--allow-file-access-from-files", self.calls(site)[0].split())

    def pages(self):
        """A render-profile browser with a plain page and a site page: (browser, plain, site)."""
        b, errors = browserlib.launch(BROWSER, profile="render")
        self.assertIsNotNone(b, errors)
        self.addCleanup(b.close)
        return b, b.new_page(viewport=(64, 48), plain=True), b.new_page(viewport=(64, 48))

    @needs_browser
    def test_plain_page_does_not_override_fonts_or_locale(self):
        # what a site page emulates and a plain page leaves to the browser: reduced motion and the en-US locale (font
        # families are set in the same call list; the locale case with a known default is below). The site page's
        # values hold on every platform. A plain page gets the system's own setting: on macOS that is the user's
        # "Reduce motion" (on, on the GitHub macOS runner), so its value is checked only where the default is known
        _, plain, site = self.pages()
        reduce = "matchMedia('(prefers-reduced-motion: reduce)').matches"
        if sys.platform != "darwin":
            self.assertIs(plain.eval(reduce), False)
        self.assertIs(site.evaluate(f"() => {reduce}"), True)
        self.assertEqual(site.evaluate("() => navigator.language"), "en-US")

    @needs_browser
    @linux_only
    def test_plain_page_keeps_the_browser_locale(self):
        # Chrome takes its locale from LANG/LANGUAGE/LC_ALL on Linux only (macOS and Windows: the system settings)
        self.env(LANG="tr_TR.UTF-8", LANGUAGE="tr_TR:tr", LC_ALL="tr_TR.UTF-8")
        _, plain, site = self.pages()
        self.assertEqual(plain.eval("navigator.language"), "tr-TR")
        self.assertEqual(site.evaluate("() => navigator.language"), "en-US")


class RenderPathNames(_Start):
    """No browser needed, every platform: render_png keeps no DevTools client of its own, and a pinned list naming no
    file is said by render, screenshot_html and the CLI."""

    def test_no_private_client_left(self):
        for name in ("_WebSocket", "_Page", "_launch", "_launch_once", "_page_ws", "_tempdir", "_stop"):
            self.assertFalse(hasattr(rp, name), name)

    def test_pinned_list_naming_no_file_is_said_by_render(self):
        self.pin(os.path.join(self.tmp, "no-such-chrome"))
        for draw in (lambda: rp.render(self.html, os.path.join(self.tmp, "a.png"), 64, 48, probe=False),
                     lambda: rp.screenshot_html(self.html, os.path.join(self.tmp, "b.png"), 64, 48)):
            with self.assertRaises(RuntimeError) as cm:
                draw()
            self.assertEqual(str(cm.exception), browserlib.no_browser())
            self.assertIn("BRAND_IDENTITY_BROWSER", str(cm.exception))
        r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "render_png.py"), self.html, "-o",
                            os.path.join(self.tmp, "c.png")], capture_output=True, text=True, encoding="utf-8",
                           env=dict(os.environ), stdin=subprocess.DEVNULL, timeout=60)
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)


class StartupDetails(_Tmp):
    """The stderr line a failed start reports, and the browser's environment."""

    def test_socket_line_wins_over_sandbox_and_last_lines(self):
        log = os.path.join(self.tmp, "chrome.stderr.log")
        Path(log).write_text(f"{SANDBOX_MSG}\n{SOCKET_BAN}\n[1:1:ERROR:chrome_main.cc] Aborting.\n",
                             encoding="utf-8")
        self.assertEqual(browserlib.stderr_hint(log), SOCKET_BAN)
        Path(log).write_text(f"{SANDBOX_MSG}\nlast line\n", encoding="utf-8")
        self.assertEqual(browserlib.stderr_hint(log), SANDBOX_MSG)

    @posix_only
    def test_pipe_start_waits_at_most_30_seconds(self):
        # a browser that never answers on the pipe: the start gives up after min(timeout, 30), as on the websocket
        hung = self.fake("hung-chrome", "sleep 20\n")
        waited = []

        def client(_browser, timeout=60):
            waited.append(timeout)
            raise browserlib.CDPError("no reply")
        with mock.patch.object(browserlib, "Client", client), mock.patch.object(browserlib, "_DEAD", {}):
            with self.assertRaises(browserlib.CDPError):
                browserlib.Browser(hung, timeout=90, pipe=True, profile="render")
        self.assertEqual(waited, [30])

    def test_macos_gets_its_own_tmpdir_variable(self):
        with mock.patch.object(sys, "platform", "darwin"):
            env = browserlib.browser_env("/tmp/bi-sock-x")
        self.assertEqual(env["TMPDIR"], "/tmp/bi-sock-x")
        self.assertEqual(env["MAC_CHROMIUM_TMPDIR"], "/tmp/bi-sock-x")
        with mock.patch.object(sys, "platform", "linux"):
            self.assertNotIn("MAC_CHROMIUM_TMPDIR", browserlib.browser_env("/tmp/bi-sock-x"))

    def test_no_socket_base_is_a_warning_when_a_browser_started(self):
        import brand
        ok = {"browser": "/x/chrome", "ok": True, "no_sandbox": False, "seconds": 0.4, "error": None,
              "tried": [{"browser": "/x/chrome", "ok": True, "error": None}]}
        with mock.patch.object(browserlib, "check", return_value=ok), \
                mock.patch.object(browserlib, "no_socket_base", return_value="No directory is short enough."):
            line, r = brand._browser_line()
        self.assertTrue(r["ok"])
        self.assertIn("[ok] browser: /x/chrome", line)
        self.assertIn("[warn] No directory is short enough.", line)
        self.assertNotIn("     No directory", line)


class NoBrowserSwitch(unittest.TestCase):
    """BRAND_IDENTITY_BROWSER=none (any case) hides every browser; CI's browserless job relies on it."""

    def test_none_hides_every_browser(self):
        with mock.patch.dict(os.environ, {"BRAND_IDENTITY_BROWSER": "none"}):
            self.assertIsNone(rp.find_browser())
            self.assertEqual(rp.browser_candidates(), [])
            self.assertEqual(browserlib.candidates(), [])

    def test_which_exits_3_with_none(self):
        env = dict(os.environ, BRAND_IDENTITY_BROWSER="NONE")
        r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "render_png.py"), "--which"], capture_output=True,
                           text=True, encoding="utf-8", env=env, stdin=subprocess.DEVNULL, timeout=60)
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
