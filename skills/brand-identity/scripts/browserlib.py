"""The browser layer (standard library only): which Chromium-based browser to use, how it starts, and the one Chrome
DevTools protocol client of the skill, for the live-site tool (site_palette.py) and the render path (render_png.py).
render_png.py imports it; it never imports render_png.

  candidates()        the one browser list of the render path and the site tool: BRAND_IDENTITY_BROWSER (the whole
                      list when set), else CHROMIUM_PATH and discovery (Chrome, Chromium, Edge, Playwright Chromium,
                      Brave, Playwright headless shell)
  first_that_starts() the one candidate loop: each candidate in order until one starts, one error line per candidate;
                      one that exited during start-up is not started again in this process (StartupExit)
  start_browser()     a start with the sandbox, again with --no-sandbox when the browser exits during start-up
  socket_base()       where the browser's own short TMPDIR folder goes (POSIX): its SingletonSocket path must fit the
                      104-byte Unix socket path of macOS
  check()             the `check` command: start the browser for real (render profile) and report every candidate
  session()           the render session: one render-profile browser per process, drawn in one page (own window and
                      browser context) at a time under its lock; closed by close_sessions() (end of a command, atexit)

Two start-up profiles (PROFILES): "site" is Playwright's command line below, for third-party pages; "render" is the
render path's own (RENDER_SWITCHES: software GL through ANGLE, file access from file:// pages for fonts outside the
page's folder), for the skill's own pages. Its pages are plain (Client.new_page(plain=True)): only the device metrics
(and a given prefers-color-scheme) are emulated, so a document draws as the browser draws it.

The driver does what the former Node tool got from playwright-core, with the same Chrome settings, so the pages
render and measure the same way:

  launch()            Chrome with Playwright's switches (site profile) (headless, --hide-scrollbars, hover/pointer blink settings,
                      --force-color-profile=srgb, CDPScreenshotNewSurface, ...) except --no-sandbox; a pipe on
                      Linux and macOS, the websocket port on Windows
  Browser.new_page()  an incognito browser context per page (Target.createBrowserContext), emulated before its
                      first load: viewport and screen, device scale, mobile + touch, user agent and client hints,
                      locale en-US, prefers-color-scheme / prefers-reduced-motion, bypass CSP, ignore HTTPS errors,
                      focus emulation, Playwright's default font families for headless
  Page.goto()         Page.navigate + commit + DOMContentLoaded, main-document response (status, headers)
  Page.wait_for_load_state("networkidle")   Playwright's per-frame model: a frame is idle 500 ms after its last
                      request ends; the page is idle when every frame is; the state is sticky until the next commit
  Page.evaluate()     a function's source called with an argument in the page's main world; values cross as a
                      tree that keeps NaN, Infinity, -0 and undefined (like Playwright's serializer)
  Page.screenshot()   viewport / full page with a clip, element shots, raw clips; animations finished or cancelled
                      and carets hidden in every frame first (Playwright's screenshotter), fonts awaited
  Page.route_stylesheets(fn)   stylesheet responses rewritten before the page sees them (Fetch, response stage)
  Page.stylesheet_texts()      bodies of the stylesheets the page loaded (what page.on('response') collected)

Out-of-process iframes and workers are attached and set up like the page (Target.setAutoAttach), as Playwright does.
docs/architecture.md section 4.6 has the Playwright-to-CDP table.
"""
import atexit
import base64
import contextlib
import glob
import json
import math
import os
import re
import select
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

sys.dont_write_bytecode = True

UTILITY_WORLD = "__bi_utility_world__"
_TRACE = open(os.environ["BI_CDP_TRACE"], "a", encoding="utf-8") if os.environ.get("BI_CDP_TRACE") else None
IDLE_MS = 500

# Playwright 1.63 chromiumSwitches + headless arguments (server/chromium/chromiumSwitches.ts, chromium.ts).
DISABLED_FEATURES = ("AvoidUnnecessaryBeforeUnloadCheckSync,DestroyProfileOnBrowserClose,DialMediaRouteProvider,"
                     "GlobalMediaControls,HttpsUpgrades,LensOverlay,MediaRouter,PaintHolding,"
                     "ThirdPartyStoragePartitioning,BlockOriginHeaderModificationOnRedirect,Translate,AutoDeElevate,"
                     "OptimizationHints,msForceBrowserSignIn,msEdgeUpdateLaunchServicesPreferredVersion")
SWITCHES = [
    "--disable-field-trial-config", "--disable-background-networking", "--disable-background-timer-throttling",
    "--disable-backgrounding-occluded-windows", "--disable-back-forward-cache", "--disable-breakpad",
    "--disable-client-side-phishing-detection", "--disable-component-extensions-with-background-pages",
    "--disable-component-update", "--no-default-browser-check", "--disable-default-apps", "--disable-dev-shm-usage",
    "--disable-edgeupdater", "--disable-extensions", "--disable-features=" + DISABLED_FEATURES,
    "--enable-features=CDPScreenshotNewSurface", "--allow-pre-commit-input", "--disable-hang-monitor",
    "--disable-ipc-flooding-protection", "--disable-popup-blocking", "--disable-prompt-on-repost",
    "--disable-renderer-backgrounding", "--disable-updater-scheduler", "--force-color-profile=srgb",
    "--metrics-recording-only", "--no-first-run", "--password-store=basic", "--use-mock-keychain",
    "--no-service-autorun", "--export-tagged-pdf", "--disable-search-engine-choice-screen",
    "--unsafely-disable-devtools-self-xss-warnings", "--edge-skip-compat-layer-relaunch", "--disable-infobars",
    "--disable-search-engine-choice-screen", "--disable-sync", "--enable-unsafe-swiftshader", "--headless",
    "--hide-scrollbars", "--mute-audio",
    "--blink-settings=primaryHoverType=2,availableHoverTypes=2,primaryPointerType=4,availablePointerTypes=4",
]
# The render profile: render_png's command line (headless, the DevTools transport, the profile folder and --no-sandbox
# are added per start). Software GL through ANGLE, not --disable-gpu: Brave 157 headless repeats the top-left tile at
# 2x with that flag. --allow-file-access-from-files: cards load their fonts from file:// paths outside their folder.
# The three --disable-*background* switches (as in SWITCHES): render_png.render_many draws several windows at once, and
# SETTLE_JS waits for requestAnimationFrame, which a window in the background must not have throttled.
RENDER_SWITCHES = [
    "--use-angle=swiftshader", "--hide-scrollbars", "--no-first-run", "--no-default-browser-check",
    "--disable-extensions", "--mute-audio", "--use-mock-keychain", "--password-store=basic",
    "--disable-background-networking", "--disable-component-update", "--disable-sync", "--force-color-profile=srgb",
    "--allow-file-access-from-files", "--disable-background-timer-throttling", "--disable-renderer-backgrounding",
    "--disable-backgrounding-occluded-windows",
]
PROFILES = ("site", "render")

# Playwright also passes --no-sandbox. Here the sandbox stays on (these are third-party pages) and --no-sandbox is
# added only when the browser cannot start with it (start_browser: containers without user namespaces).

# Playwright's default font families for headless Chromium (server/chromium/defaultFontFamilies.ts).
FONT_FAMILIES = {
    "linux": {"fontFamilies": {"standard": "Times New Roman", "fixed": "Monospace", "serif": "Times New Roman",
                               "sansSerif": "Arial", "cursive": "Comic Sans MS", "fantasy": "Impact"}},
    "mac": {"fontFamilies": {"standard": "Times", "fixed": "Courier", "serif": "Times", "sansSerif": "Helvetica",
                             "cursive": "Apple Chancery", "fantasy": "Papyrus"},
            "forScripts": [
                {"script": "jpan", "fontFamilies": {"standard": "Hiragino Kaku Gothic ProN", "fixed": "Osaka-Mono",
                                                    "serif": "Hiragino Mincho ProN",
                                                    "sansSerif": "Hiragino Kaku Gothic ProN"}},
                {"script": "hang", "fontFamilies": {"standard": "Apple SD Gothic Neo", "serif": "AppleMyungjo",
                                                    "sansSerif": "Apple SD Gothic Neo"}},
                {"script": "hans", "fontFamilies": {"standard": ",PingFang SC,STHeiti", "serif": "Songti SC",
                                                    "sansSerif": ",PingFang SC,STHeiti", "cursive": "Kaiti SC"}},
                {"script": "hant", "fontFamilies": {"standard": ",PingFang TC,Heiti TC", "serif": "Songti TC",
                                                    "sansSerif": ",PingFang TC,Heiti TC", "cursive": "Kaiti TC"}}]},
    "win": {"fontFamilies": {"standard": "Times New Roman", "fixed": "Consolas", "serif": "Times New Roman",
                             "sansSerif": "Arial", "cursive": "Comic Sans MS", "fantasy": "Impact"},
            "forScripts": [
                {"script": "cyrl", "fontFamilies": {"standard": "Times New Roman", "fixed": "Courier New",
                                                    "serif": "Times New Roman", "sansSerif": "Arial"}},
                {"script": "arab", "fontFamilies": {"fixed": "Courier New", "sansSerif": "Segoe UI"}},
                {"script": "grek", "fontFamilies": {"standard": "Times New Roman", "fixed": "Courier New",
                                                    "serif": "Times New Roman", "sansSerif": "Arial"}},
                {"script": "jpan", "fontFamilies": {"standard": ",Meiryo,Yu Gothic", "fixed": "MS Gothic",
                                                    "serif": ",Yu Mincho,MS PMincho", "sansSerif": ",Meiryo,Yu Gothic"}},
                {"script": "hang", "fontFamilies": {"standard": "Malgun Gothic", "fixed": "Gulimche",
                                                    "serif": "Batang", "sansSerif": "Malgun Gothic",
                                                    "cursive": "Gungsuh"}},
                {"script": "hans", "fontFamilies": {"standard": "Microsoft YaHei", "fixed": "NSimsun",
                                                    "serif": "Simsun", "sansSerif": "Microsoft YaHei",
                                                    "cursive": "KaiTi"}},
                {"script": "hant", "fontFamilies": {"standard": "Microsoft JhengHei", "fixed": "MingLiU",
                                                    "serif": "PMingLiU", "sansSerif": "Microsoft JhengHei",
                                                    "cursive": "DFKai-SB"}}]},
}


# ----------------------------------------------------------------------------- browser discovery

def _which_all(names):
    out = []
    for n in names:
        p = shutil.which(n)
        if p:
            out.append(p)
    return out


def _playwright_roots():
    roots = []
    env = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if env and env != "0":
        roots.append(env)
    home = Path.home()
    if sys.platform == "darwin":
        roots.append(str(home / "Library" / "Caches" / "ms-playwright"))
    elif os.name == "nt":
        roots.append(os.path.join(os.environ.get("LOCALAPPDATA", str(home / "AppData" / "Local")), "ms-playwright"))
    else:
        roots.append(os.path.join(os.environ.get("XDG_CACHE_HOME", str(home / ".cache")), "ms-playwright"))
    return roots


def _rev(path):
    m = re.search(r"chromium(?:_headless_shell)?-(\d+)", path)
    return int(m.group(1)) if m else 0


def playwright_browsers(headless_shell=False):
    """Chromium executables in the Playwright cache, newest revision first."""
    if headless_shell:
        pats = ["chromium_headless_shell-*/*/chrome-headless-shell", "chromium_headless_shell-*/*/chrome-headless-shell.exe",
                "chromium_headless_shell-*/*/headless_shell", "chromium_headless_shell-*/*/headless_shell.exe"]
    else:
        pats = ["chromium-*/chrome-linux*/chrome", "chromium-*/chrome-win*/chrome.exe",
                "chromium-*/chrome-mac*/Chromium.app/Contents/MacOS/Chromium",
                "chromium-*/chrome-mac*/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing"]
    found = []
    for root in _playwright_roots():
        for pat in pats:
            found.extend(glob.glob(os.path.join(root, pat)))
    return sorted(set(found), key=_rev, reverse=True)


def browser_hidden():
    """True when BRAND_IDENTITY_BROWSER=none (any case): every browser search finds nothing (CI's browserless job)."""
    return os.environ.get("BRAND_IDENTITY_BROWSER", "").strip().lower() == "none"


def pinned():
    """True when BRAND_IDENTITY_BROWSER is set (a blank value is unset): its paths are then the whole candidate list
    (no discovery)."""
    return bool(os.environ.get("BRAND_IDENTITY_BROWSER", "").strip())


def candidates():
    """Browser executables in preference order (existing files only, each real file once); none when
    browser_hidden(). With BRAND_IDENTITY_BROWSER set, only its paths (several separated by os.pathsep, in that
    order); otherwise CHROMIUM_PATH (a hint) and then discovery: Google Chrome, Chromium, Microsoft Edge, Playwright
    cache Chromium (newest revision first), Brave, Playwright headless shell."""
    if browser_hidden():
        return []
    if pinned():
        c = os.environ["BRAND_IDENTITY_BROWSER"].split(os.pathsep)
    else:
        c = [os.environ.get("CHROMIUM_PATH")] + _discovered()
    seen, out = set(), []
    for p in c:
        if p and os.path.isfile(p):
            real = os.path.realpath(p)
            if real not in seen:
                seen.add(real)
                out.append(p)
    return out


def _discovered():
    c = []
    if sys.platform == "darwin":
        apps = ["Google Chrome", "Chromium", "Microsoft Edge"]
        c += [f"/Applications/{a}.app/Contents/MacOS/{a}" for a in apps]
        c += [str(Path.home() / "Applications" / f"{a}.app" / "Contents" / "MacOS" / a) for a in apps]
    elif os.name == "nt":
        bases = [os.environ.get(k) for k in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
        for b in filter(None, bases):
            c += [os.path.join(b, "Google", "Chrome", "Application", "chrome.exe"),
                  os.path.join(b, "Chromium", "Application", "chrome.exe"),
                  os.path.join(b, "Microsoft", "Edge", "Application", "msedge.exe")]
    else:
        c += _which_all(["google-chrome", "google-chrome-stable", "chromium", "chromium-browser",
                         "microsoft-edge", "microsoft-edge-stable"])
    c += playwright_browsers()
    if sys.platform == "darwin":
        c.append("/Applications/Brave Browser.app/Contents/MacOS/Brave Browser")
    elif os.name == "nt":
        for b in filter(None, [os.environ.get("PROGRAMFILES"), os.environ.get("LOCALAPPDATA")]):
            c.append(os.path.join(b, "BraveSoftware", "Brave-Browser", "Application", "brave.exe"))
    else:
        c += _which_all(["brave", "brave-browser"])
    c += playwright_browsers(headless_shell=True)
    return c


NO_BROWSER = ("no Chromium-based browser found. Install Google Chrome or Chromium, or set "
              "BRAND_IDENTITY_BROWSER=/path/to/chrome (a Playwright Chromium in ~/.cache/ms-playwright also works).")


def no_browser():
    """What to tell the user when candidates() is empty: NO_BROWSER, or that BRAND_IDENTITY_BROWSER names no file."""
    if pinned() and not browser_hidden():
        return (f"BRAND_IDENTITY_BROWSER names no existing file: {os.environ['BRAND_IDENTITY_BROWSER']}. "
                f"Give the path of a Chromium-based browser (several separated by {os.pathsep!r}), or unset it to "
                "use the installed one.")
    return NO_BROWSER


# ----------------------------------------------------------------------------- start-up (render path and site tool)

class StartupExit(RuntimeError):
    """The browser process exited before its DevTools endpoint was ready."""


_NO_SANDBOX = set()  # real paths of browsers that started only with --no-sandbox in this process
_DEAD = {}  # real path -> its error line: browsers that exited during start-up in this process (not started again)
LAUNCHES = []  # every browser process started in this process (its path; the --no-sandbox retry is not counted)

# Localhost DevTools requests never go through a proxy: urlopen() follows HTTP_PROXY and, on Windows, the system
# proxy in the registry, which does not bypass 127.0.0.1 unless NO_PROXY names it.
_LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def local_urlopen(url, timeout):
    """GET a http://127.0.0.1 DevTools URL directly, ignoring proxy settings."""
    return _LOCAL.open(url, timeout=timeout)


def _no_sandbox_first(browser):
    """--no-sandbox from the start: as root (Chrome refuses its sandbox there), or when this browser already failed
    to start with the sandbox in this process."""
    if os.name != "nt" and hasattr(os, "geteuid") and os.geteuid() == 0:
        return True
    return os.path.realpath(browser) in _NO_SANDBOX


def start_browser(browser, start):
    """Call start(no_sandbox) and return (its result, no_sandbox).

    The sandbox stays on by default (the live-site tool opens third-party pages). When the browser exits during
    start-up with it on, as in a container or CI runner without user namespaces ("No usable sandbox!"), start once
    more with --no-sandbox and remember that for this browser. `start` raises StartupExit for an early exit and
    cleans up after itself."""
    no_sandbox = _no_sandbox_first(browser)
    LAUNCHES.append(browser)
    try:
        return start(no_sandbox), no_sandbox
    except StartupExit as first:
        if no_sandbox or os.name == "nt":
            raise
        try:
            result = start(True)
        except StartupExit as second:
            raise StartupExit(f"{first}; with --no-sandbox: {second}") from None
    _NO_SANDBOX.add(os.path.realpath(browser))
    return result, True


def first_that_starts(start, executable=None, cands=None):
    """Call start(candidate) for `executable` alone, else for each of `cands` (default candidates()) in order, until
    one returns. Returns (its result or None, the candidate or None, [one "path: reason" line per candidate that did
    not start]).

    A candidate that exits during start-up (StartupExit) is dead for the rest of this process: it is not started
    again, its line is reported again. A time-out or any other error is not remembered (the next call tries it)."""
    errors = []
    for exe in ([executable] if executable else candidates() if cands is None else cands):
        real = os.path.realpath(exe)
        if real in _DEAD:
            errors.append(_DEAD[real])
            continue
        try:
            return start(exe), exe, errors
        except (RuntimeError, OSError, ValueError, KeyError) as exc:  # StartupExit and CDPError are RuntimeErrors
            line = f"{exe}: {str(exc).splitlines()[0] if str(exc) else type(exc).__name__}"
            if isinstance(exc, StartupExit):
                _DEAD[real] = line
            errors.append(line)
    return None, None, errors


def next_candidate(executable):
    """The first candidate after `executable` in candidates() that is not dead in this process, else None."""
    cands = candidates()
    reals = [os.path.realpath(c) for c in cands]
    real = os.path.realpath(executable)
    if real not in reals:
        return None
    i = reals.index(real) + 1
    return next((c for c, r in zip(cands[i:], reals[i:]) if r not in _DEAD), None)


# The browser's TMPDIR on POSIX is a folder of our own (bi-sock-XXXXXXXX), where it makes the folder of its process
# singleton socket: <prefix>XXXXXX/SingletonSocket. A Unix socket path has 104 bytes on macOS (108 on Linux), the
# final NUL included. Prefixes measured on Linux (2026-12-07): Google Chrome 158 com.google.Chrome., Chromium and Brave
# org.chromium.Chromium.; the headless shell makes no socket; Edge was not measured (com.microsoft.Edge. is shorter).
SOCKET_PREFIXES = ("com.google.Chrome.", "org.chromium.Chromium.")
SOCKET_PATH_MAX = 103
SOCKET_BASES = ("/tmp", "/var/tmp")  # tried after the default temp folder, before the user cache


def _user_cache():
    if sys.platform == "darwin":
        return str(Path.home() / "Library" / "Caches")
    return os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")


def _socket_bases(default=None):
    out = []
    for b in (default or tempfile.gettempdir(), *SOCKET_BASES, _user_cache()):
        b = os.path.abspath(b) if b else None
        if b and b not in out:
            out.append(b)
    return out


def _socket_fits(base):
    longest = max(len(p) for p in SOCKET_PREFIXES) + len("XXXXXX")
    path = os.path.join(base, "bi-sock-" + "X" * 8, "X" * longest, "SingletonSocket")
    return len(os.fsencode(path)) <= SOCKET_PATH_MAX


def socket_base(default=None):
    """The folder for the browser's own socket folder: `default` (the temp folder when None) if it is writable and
    short enough for the longest prefix, else /tmp, /var/tmp, the user cache; None when none is."""
    for b in _socket_bases(default):
        if os.path.isdir(b) and os.access(b, os.W_OK | os.X_OK) and _socket_fits(b):
            return b
    return None


def no_socket_base():
    """`check`'s line when no folder is short enough for the browser's socket (POSIX), else None."""
    if os.name != "posix" or socket_base():
        return None
    return (f"No directory is short enough for the browser's socket (tried {', '.join(_socket_bases())}); "
            "set TMPDIR to a short writable path.")


def new_socket_dir():
    """POSIX: a new folder (0700) for the browser's TMPDIR, in socket_base() (the temp folder when none fits). The
    caller removes it after the browser. Windows: None (no Unix socket there)."""
    if os.name != "posix":
        return None
    return tempfile.mkdtemp(prefix="bi-sock-", dir=socket_base())


@contextlib.contextmanager
def own_socket_dir():
    """new_socket_dir() for the length of a with block."""
    path = new_socket_dir()
    try:
        yield path
    finally:
        if path:
            shutil.rmtree(path, ignore_errors=True)


def browser_env(socket_dir):
    """The browser's environment: ours with TMPDIR=socket_dir (None: inherit ours). On macOS Chromium reads
    MAC_CHROMIUM_TMPDIR instead of TMPDIR, so both are set."""
    if socket_dir is None:
        return None
    env = dict(os.environ, TMPDIR=socket_dir)
    if sys.platform == "darwin":
        env["MAC_CHROMIUM_TMPDIR"] = socket_dir
    return env


def stderr_log(profile):
    """Where the browser's stderr goes: a file beside its profile (read only to explain a failed start)."""
    return profile + ".stderr.log"


def stderr_hint(path):
    """The most telling line of a browser's stderr: a refused socket (socket() failed, the process singleton), else
    one that mentions the sandbox, else the last one."""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            lines = [ln.strip() for ln in fh.read().splitlines() if ln.strip()]
    except OSError:
        return ""
    if not lines:
        return ""
    pick = next((ln for ln in lines if "socket() failed" in ln or "process_singleton" in ln),
                next((ln for ln in lines if "sandbox" in ln.lower()), lines[-1]))
    return pick if len(pick) <= 240 else pick[:237] + "..."


def spawn(cmd, profile, **kw):
    """Popen with stdin/stdout closed and stderr to stderr_log(profile). POSIX: no core dumps (RLIMIT_CORE 0) for the
    browser and its helpers; where the kernel pipes core dumps to a collector (systemd-coredump, apport), a crashed
    page's renderer stays alive while it is dumped (55 s measured) and the browser reports the crash only after."""
    os.makedirs(os.path.dirname(profile) or ".", exist_ok=True)
    if os.name == "posix":
        import resource
        then = kw.pop("preexec_fn", None)
        hard = resource.getrlimit(resource.RLIMIT_CORE)[1]

        # preexec_fn runs in the forked child, and prestart() starts browsers from a background thread, where CPython
        # calls preexec_fn unsafe: keep this hook (and _start_pipe's fds) to setrlimit/dup/dup2, nothing more
        def preexec():
            resource.setrlimit(resource.RLIMIT_CORE, (0, hard))
            if then:
                then()
        kw["preexec_fn"] = preexec
    with open(stderr_log(profile), "wb") as err:
        return subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=err, stdin=subprocess.DEVNULL, **kw)


def exited(browser, proc, profile):
    """StartupExit for a browser that is gone, with the useful stderr line."""
    hint = stderr_hint(stderr_log(profile))
    return StartupExit(f"{browser} exited during start-up (code {proc.returncode})" + (f": {hint}" if hint else ""))


@contextlib.contextmanager
def _tempdir():
    """mkdtemp whose cleanup never raises (Windows can keep Chrome's profile files locked)."""
    path = tempfile.mkdtemp(prefix="bi-render-")
    try:
        yield path
    finally:
        for _ in range(10):
            shutil.rmtree(path, ignore_errors=True)
            if not os.path.exists(path):
                break
            time.sleep(0.3)


def _stop(proc):
    """Stop the browser and its helper processes."""
    if proc.poll() is not None:
        return
    if os.name == "nt":
        # /T takes the renderer and GPU helpers down with the main process
        kill = ["taskkill", "/F", "/T", "/PID", f"{proc.pid}"]
        subprocess.run(kill, capture_output=True, check=False)
    else:
        proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()


class CDPError(RuntimeError):
    """A protocol call failed; `.message` is the browser's text."""


class TargetCrashed(CDPError):
    """The page's target crashed (Inspector.targetCrashed): its pending and later calls raise this at once (issue #8)."""


class BrowserExited(CDPError, StartupExit):
    """The browser process exited during start-up."""


class NavigationError(RuntimeError):
    """page.goto failed; the message reads like Playwright's (`page.goto: net::ERR_... at URL`). `detail` says, for a
    timeout, which step never finished and what the page had reached by then (one line, for diagnosis). `code`
    (navigation-timeout, navigation-interrupted) marks a failure whose `page_url` is the URL the page ended on: the
    site's choice, untrusted, never part of the message or the detail."""

    def __init__(self, message, detail=None, code=None, page_url=None):
        super().__init__(message)
        self.detail, self.code, self.page_url = detail, code, page_url


class PageError(RuntimeError):
    """A script evaluated in a page threw. The message is the tool's code (`page.evaluate: page-error`); the thrown
    message (its first line) is the page's own text, untrusted, in `detail`: print it only as data, never as is."""
    code = "page-error"

    def __init__(self, detail):
        super().__init__(f"page.evaluate: {self.code}")
        self.detail = detail


# ----------------------------------------------------------------------------- values across the protocol

class _Undefined:
    """JavaScript undefined coming back from a page: dropped from objects, null in arrays (JSON.stringify)."""
    __slots__ = ()

    def __bool__(self):
        return False

    def __repr__(self):
        return "UNDEFINED"


UNDEFINED = _Undefined()

# JS side of the bridge: SER turns any value into the tree, REV turns a tree back into a value.
BRIDGE_SER = r"""(function __biSer(v) {
  if (v === undefined || typeof v === 'symbol' || typeof v === 'function') return { s: 'undefined' };
  if (v === null || typeof v === 'boolean' || typeof v === 'string') return v;
  if (typeof v === 'number') {
    if (v !== v) return { s: 'NaN' };
    if (v === Infinity) return { s: 'Infinity' };
    if (v === -Infinity) return { s: '-Infinity' };
    if (v === 0 && 1 / v < 0) return { s: '-0' };
    return v;
  }
  if (typeof v === 'bigint') return v.toString();
  if (typeof Node === 'function' && v instanceof Node) return 'ref: <Node>';
  if (Array.isArray(v)) { const a = []; for (let i = 0; i < v.length; i++) a.push(__biSer(v[i])); return { a }; }
  if (typeof v === 'object') {
    const o = [];
    for (const k of Object.keys(v)) { let x; try { x = v[k]; } catch (e) { continue; } o.push([k, __biSer(x)]); }
    return { o };
  }
  return { s: 'undefined' };
})"""
BRIDGE_REV = r"""(function __biRev(t) {
  if (t === null || typeof t !== 'object') return t;
  if ('s' in t) return t.s === 'NaN' ? NaN : t.s === 'Infinity' ? Infinity : t.s === '-Infinity' ? -Infinity : t.s === '-0' ? -0 : undefined;
  if ('a' in t) { const r = []; for (const x of t.a) r.push(__biRev(x)); return r; }
  const r = {};
  for (const [k, x] of t.o) { if (k === '__proto__') continue; r[k] = __biRev(x); }
  return r;
})"""


def to_tree(v):
    """Python value -> bridge tree (float('nan') -> NaN, -0.0 -> -0, UNDEFINED -> undefined)."""
    if v is UNDEFINED:
        return {"s": "undefined"}
    if v is None or isinstance(v, (bool, str)):
        return v
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        if math.isnan(v):
            return {"s": "NaN"}
        if math.isinf(v):
            return {"s": "Infinity" if v > 0 else "-Infinity"}
        if v == 0 and math.copysign(1.0, v) < 0:
            return {"s": "-0"}
        return v
    if isinstance(v, (list, tuple)):
        return {"a": [to_tree(x) for x in v]}
    if isinstance(v, dict):
        return {"o": [[str(k), to_tree(x)] for k, x in v.items()]}
    raise TypeError(f"cannot send {type(v).__name__} to the page")


_SPECIAL = {"NaN": float("nan"), "Infinity": float("inf"), "-Infinity": float("-inf"), "-0": -0.0}


def from_tree(t):
    """Bridge tree -> Python value (JS object key order kept)."""
    if isinstance(t, dict):
        if "s" in t:
            return _SPECIAL.get(t["s"], UNDEFINED)
        if "a" in t:
            return [from_tree(x) for x in t["a"]]
        return {k: from_tree(x) for k, x in t["o"]}
    return t


def call_expression(fn_source, arg):
    """`(fn)(arg)` for Runtime.evaluate: the function's own source, the argument revived from its tree, the result
    serialized to a tree (awaited when it is a promise). The page's globals are not touched."""
    arg_json = json.dumps(to_tree(arg))
    return (f"(async () => {{ const __biSer = {BRIDGE_SER}; const __biRev = {BRIDGE_REV};\n"
            f"const __biFn = ({fn_source});\nreturn __biSer(await __biFn(__biRev({arg_json})));\n}})()")


# ----------------------------------------------------------------------------- JSON exactly as JSON.stringify writes it

def js_number(x):
    """Number.prototype.toString for a finite double (ECMAScript Number::toString): shortest round-trip digits,
    decimal notation for 1e-7 < |x| < 1e21, else exponent form."""
    if isinstance(x, bool):
        return "true" if x else "false"
    if isinstance(x, int):
        if abs(x) <= 2 ** 53:
            return str(x)
        x = float(x)
    if x != x:
        return "NaN"
    if math.isinf(x):
        return "Infinity" if x > 0 else "-Infinity"
    if x == 0:
        return "0"
    sign = "-" if x < 0 else ""
    mant, _, exp = repr(abs(x)).partition("e")  # repr = shortest round-trip digits, as ECMAScript requires
    ip, _, fp = mant.partition(".")
    all_digits = ip + fp
    lead = len(all_digits) - len(all_digits.lstrip("0"))
    s = all_digits.lstrip("0").rstrip("0")
    k = len(s)
    n = len(ip) - lead + (int(exp) if exp else 0)  # value = 0.s * 10^n
    if k <= n <= 21:
        return sign + s + "0" * (n - k)
    if 0 < n <= 21:
        return sign + s[:n] + "." + s[n:]
    if -6 < n <= 0:
        return sign + "0." + "0" * (-n) + s
    e = n - 1
    return sign + (s if k == 1 else s[0] + "." + s[1:]) + "e" + ("+" if e >= 0 else "-") + str(abs(e))


_ESC = {'"': '\\"', "\\": "\\\\", "\b": "\\b", "\f": "\\f", "\n": "\\n", "\r": "\\r", "\t": "\\t"}
_NEEDS_ESC = re.compile(r'["\\\x00-\x1f\ud800-\udfff]')


def js_string(s):
    """JSON.stringify of a string: control characters and lone surrogates as \\u00xx / \\udxxx, nothing else."""
    return '"' + _NEEDS_ESC.sub(lambda m: _ESC.get(m.group(0)) or "\\u%04x" % ord(m.group(0)), s) + '"'


def js_json(v, indent=2, _level=0):
    """JSON.stringify(v, null, indent) for values from json.loads / from_tree: same spacing, number and string
    formatting, NaN/Infinity as null, undefined members dropped (null in arrays)."""
    if v is None or v is UNDEFINED:
        return "null"
    if v is True:
        return "true"
    if v is False:
        return "false"
    if isinstance(v, (int, float)):
        return "null" if isinstance(v, float) and (math.isnan(v) or math.isinf(v)) else js_number(v)
    if isinstance(v, str):
        return js_string(v)
    pad = "\n" + " " * (indent * (_level + 1)) if indent else ""
    end = "\n" + " " * (indent * _level) if indent else ""
    if isinstance(v, (list, tuple)):
        if not v:
            return "[]"
        return "[" + ",".join(pad + js_json(x, indent, _level + 1) for x in v) + end + "]"
    if isinstance(v, dict):
        items = [(k, x) for k, x in v.items() if x is not UNDEFINED and not callable(x)]
        if not items:
            return "{}"
        sep = ": " if indent else ":"
        return "{" + ",".join(pad + js_string(str(k)) + sep + js_json(x, indent, _level + 1) for k, x in items) + end + "}"
    raise TypeError(f"not JSON: {type(v).__name__}")


# ----------------------------------------------------------------------------- websocket

class WebSocket:
    """RFC 6455 client for a local DevTools socket: text frames, client masking, non-blocking frame parsing (a
    timeout never leaves a half-read frame behind)."""

    def __init__(self, url, timeout=30):
        m = re.match(r"ws://([^/:]+):(\d+)(/.*)", url)
        if not m:
            raise CDPError(f"unexpected DevTools URL: {url}")
        host, port, path = m.group(1), int(m.group(2)), m.group(3)
        self.sock = socket.create_connection((host, port), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\n"
                           f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise CDPError("DevTools closed the connection during the handshake")
            head += chunk
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            raise CDPError("DevTools refused the websocket handshake")
        self.buf = bytearray(head.split(b"\r\n\r\n", 1)[1])
        self.parts = []
        self.sock.setblocking(False)
        self.closed = False  # the connection failed or was closed: no browser answers on it any more

    def _gone(self, why):
        self.closed = True
        return CDPError(why)

    def send(self, text):
        data = text.encode("utf-8")
        n = len(data)
        if n < 126:
            header = struct.pack(">BB", 0x81, 0x80 | n)
        elif n < 65536:
            header = struct.pack(">BBH", 0x81, 0x80 | 126, n)
        else:
            header = struct.pack(">BBQ", 0x81, 0x80 | 127, n)
        mask = os.urandom(4)
        masked = (int.from_bytes(data, "big") ^ int.from_bytes((mask * (n // 4 + 1))[:n], "big")).to_bytes(n, "big") \
            if n else b""
        view = memoryview(header + mask + masked)
        while view:
            try:
                sent = self.sock.send(view)
            except (BlockingIOError, InterruptedError):
                select.select([], [self.sock], [], 5)
                continue
            except OSError as exc:  # a reset (WinError 10054) or broken connection: the browser is gone
                raise self._gone(f"DevTools connection closed ({exc})") from None
            view = view[sent:]

    def poll(self, timeout):
        """Messages that arrived within `timeout` seconds (possibly none)."""
        out = self._parse()
        if out:
            return out
        r, _, _ = select.select([self.sock], [], [], max(0.0, timeout))
        if not r:
            return []
        try:
            chunk = self.sock.recv(1 << 20)
        except (BlockingIOError, InterruptedError):
            return []
        except OSError as exc:
            raise self._gone(f"DevTools connection closed ({exc})") from None
        if not chunk:
            raise self._gone("DevTools connection closed")
        self.buf += chunk
        while True:  # drain what is already there without waiting
            try:
                chunk = self.sock.recv(1 << 20)
            except (BlockingIOError, InterruptedError):
                break
            except OSError:  # the next poll() sees the reset
                break
            if not chunk:
                break
            self.buf += chunk
        return self._parse()

    def _parse(self):
        out = []
        while True:
            b = self.buf
            if len(b) < 2:
                return out
            fin, opcode, n, masked, pos = b[0] & 0x80, b[0] & 0x0F, b[1] & 0x7F, b[1] & 0x80, 2
            if n == 126:
                if len(b) < 4:
                    return out
                n, pos = struct.unpack(">H", bytes(b[2:4]))[0], 4
            elif n == 127:
                if len(b) < 10:
                    return out
                n, pos = struct.unpack(">Q", bytes(b[2:10]))[0], 10
            mask = None
            if masked:
                if len(b) < pos + 4:
                    return out
                mask, pos = bytes(b[pos:pos + 4]), pos + 4
            if len(b) < pos + n:
                return out
            payload = bytes(b[pos:pos + n])
            del self.buf[:pos + n]
            if mask:
                payload = (int.from_bytes(payload, "big") ^ int.from_bytes((mask * (n // 4 + 1))[:n], "big")).to_bytes(n, "big")
            if opcode == 0x8:
                raise self._gone("DevTools closed the connection")
            if opcode in (0x9, 0xA):
                continue
            self.parts.append(payload)
            if fin:
                out.append(b"".join(self.parts).decode("utf-8", errors="replace"))
                self.parts = []

    def close(self):
        self.closed = True
        with contextlib.suppress(Exception):
            self.sock.close()


class PipeTransport:
    """--remote-debugging-pipe (POSIX): JSON messages separated by NUL on the child's fds 3 (in) and 4 (out), the
    transport Playwright uses. Chrome renders measurably differently over the websocket port (the enumeration order
    of custom properties and image rasterization differ), so the pipe is used wherever it is available."""

    def __init__(self, read_fd, write_fd):
        self.r, self.w, self.buf = read_fd, write_fd, b""
        self.closed = False  # the pipe broke or was closed: no browser answers on it any more
        os.set_blocking(self.r, False)
        os.set_blocking(self.w, False)

    def send(self, text):
        if self.closed:
            raise CDPError("DevTools pipe closed")
        view = memoryview(text.encode("utf-8") + b"\0")
        while view:
            try:
                n = os.write(self.w, view)
            except (BlockingIOError, InterruptedError):
                select.select([], [self.w], [], 5)
                continue
            except OSError as exc:
                self.closed = True
                raise CDPError(f"DevTools pipe closed ({exc})") from None
            view = view[n:]

    def poll(self, timeout):
        out = self._parse()
        if out:
            return out
        if self.closed:
            raise CDPError("DevTools pipe closed")
        r, _, _ = select.select([self.r], [], [], max(0.0, timeout))
        if not r:
            return []
        got = False
        while True:
            try:
                chunk = os.read(self.r, 1 << 20)
            except (BlockingIOError, InterruptedError):
                break
            except OSError as exc:  # EIO, EBADF: as a reset on the websocket, the browser is gone
                self.closed = True
                raise CDPError(f"DevTools pipe closed ({exc})") from None
            if not chunk:
                if not got and not self.buf:
                    self.closed = True
                    raise CDPError("DevTools pipe closed")
                break
            got = True
            self.buf += chunk
        return self._parse()

    def _parse(self):
        out = []
        while b"\0" in self.buf:
            msg, self.buf = self.buf.split(b"\0", 1)
            out.append(msg.decode("utf-8", errors="replace"))
        return out

    def close(self):
        self.closed = True
        if self.r is None:
            return
        for fd in (self.r, self.w):
            with contextlib.suppress(OSError):
                os.close(fd)
        self.r = self.w = None


# ----------------------------------------------------------------------------- connection and event loop

UNABLE_TO_CAPTURE = "Unable to capture screenshot"  # Page.captureScreenshot's error when no frame could be copied
CRASH_AFTER_CAPTURE = 1.0  # seconds a failed capture waits for its page's crash event (measured 5-11 ms after it)


class Connection:
    """One browser websocket, flat sessions. Single-threaded: waiting for a reply pumps events, fires timers and runs
    deferred tasks (stylesheet rewrites) one at a time."""

    def __init__(self, transport):
        self.ws = transport if not isinstance(transport, str) else WebSocket(transport)
        self.next_id = 0
        self.replies = {}
        self.listeners = {}      # (session id, or None for the browser, method) -> [callbacks]
        self.timers = []         # [deadline, seq, callback, alive]
        self.tasks = []
        self.in_task = False
        self._seq = 0
        self.crashed = set()     # session ids of page targets that crashed (Page records them)
        self.abandoned = set()   # ids of calls given up (their page crashed): their replies are dropped on arrival

    # -- protocol
    def send(self, method, params=None, session=None):
        self.next_id += 1
        msg = {"id": self.next_id, "method": method, "params": params or {}}
        if session:
            msg["sessionId"] = session
        if _TRACE:
            _TRACE.write(f"{time.monotonic():.3f} SEND {json.dumps(msg)[:400]}\n")
        self.ws.send(json.dumps(msg))
        return self.next_id

    def call(self, method, params=None, session=None, timeout=60):
        """A protocol call and its result. CDPError on an error reply or a time-out; TargetCrashed at once when the
        session's page crashed, before or while the call waits (also when its reply came in the same poll as the crash)."""
        self.check_crashed(session, method)
        mid = self.send(method, params, session)
        deadline = time.monotonic() + timeout
        while mid not in self.replies:
            if session is not None and session in self.crashed:
                self.abandon(mid)
                self.check_crashed(session, method)
            left = deadline - time.monotonic()
            if left <= 0:
                raise CDPError(f"{method} timed out after {timeout} s")
            self.pump(left)
        msg = self.replies.pop(mid)
        self.check_crashed(session, method)  # the crash wins over a reply pumped with it
        if "error" in msg:
            self.crash_after(session, method, msg)
            raise CDPError(f"{method}: {msg['error'].get('message')}")
        return msg.get("result", {})

    def crash_after(self, session, method, msg):
        """TargetCrashed when the error reply `msg` is the one a pending screenshot gets as its page's renderer goes
        away ('Unable to capture screenshot'): Inspector.targetCrashed follows that reply by 5-11 ms (Task 8 measured
        it), so it is waited for up to CRASH_AFTER_CAPTURE seconds. Nothing for any other reply."""
        if session is None or UNABLE_TO_CAPTURE not in str((msg.get("error") or {}).get("message")):
            return
        self.wait(lambda: session in self.crashed, CRASH_AFTER_CAPTURE)
        self.check_crashed(session, method)

    def abandon(self, mid):
        """Give up call `mid`: its reply is dropped, now or when it arrives."""
        if self.replies.pop(mid, None) is None:
            self.abandoned.add(mid)

    def check_crashed(self, session, what):
        """TargetCrashed when `session`'s page crashed."""
        if session is not None and session in self.crashed:
            raise TargetCrashed(f"{what}: the page crashed")

    def try_call(self, method, params=None, session=None, timeout=60):
        try:
            return self.call(method, params, session, timeout)
        except CDPError:
            return None

    def on(self, method, callback, session=None):
        self.listeners.setdefault((session, method), []).append(callback)

    def off_session(self, session):
        for key in [k for k in self.listeners if k[0] == session]:
            del self.listeners[key]

    # -- timers and deferred work
    def add_timer(self, delay, callback):
        self._seq += 1
        t = [time.monotonic() + delay, self._seq, callback, True]
        self.timers.append(t)
        return t

    @staticmethod
    def cancel_timer(t):
        if t:
            t[3] = False

    def defer(self, fn):
        self.tasks.append(fn)

    def _fire_timers(self):
        now = time.monotonic()
        due = sorted((t for t in self.timers if t[3] and t[0] <= now), key=lambda t: (t[0], t[1]))
        self.timers = [t for t in self.timers if t[3] and t[0] > now]
        for t in due:
            t[3] = False
            t[2]()

    def _run_tasks(self):
        if self.in_task:
            return
        while self.tasks:
            fn = self.tasks.pop(0)
            self.in_task = True
            try:
                fn()
            finally:
                self.in_task = False

    def pump(self, timeout):
        """Handle what arrives within `timeout` seconds (shortened to the next timer)."""
        self._run_tasks()
        live = [t[0] for t in self.timers if t[3]]
        wait = min([timeout] + [max(0.0, d - time.monotonic()) for d in live])
        for raw in self.ws.poll(wait):
            msg = json.loads(raw)
            if _TRACE:
                _TRACE.write(f"{time.monotonic():.3f} RECV {raw[:300]}\n")
            if "id" in msg:
                if msg["id"] in self.abandoned:
                    self.abandoned.discard(msg["id"])
                else:
                    self.replies[msg["id"]] = msg
                continue
            method, session = msg.get("method"), msg.get("sessionId")
            for cb in list(self.listeners.get((session, method), ())):
                cb(msg.get("params") or {}, session)
        self._fire_timers()
        self._run_tasks()

    def wait(self, predicate, timeout):
        """Pump until predicate() is true; False on timeout."""
        deadline = time.monotonic() + timeout
        while not predicate():
            left = deadline - time.monotonic()
            if left <= 0:
                return False
            self.pump(min(left, 0.25))
        return True

    def sleep(self, seconds):
        deadline = time.monotonic() + seconds
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                return
            self.pump(left)

    def close(self):
        self.ws.close()


# ----------------------------------------------------------------------------- browser

def _platform(user_agent):
    if "Windows" in user_agent:
        return "win"
    if "Macintosh" in user_agent:
        return "mac"
    return "linux"


def ua_metadata(ua, mobile):
    """Client hints for a user-agent override (Playwright's calculateUserAgentMetadata)."""
    md = {"mobile": bool(mobile), "model": "", "architecture": "x86", "platform": "Windows", "platformVersion": ""}
    for pat, plat, arm in ((r"Android (\d+(\.\d+)?(\.\d+)?)", "Android", True), (r"iPhone OS (\d+(_\d+)?)", "iOS", True),
                           (r"iPad; CPU OS (\d+(_\d+)?)", "iOS", True)):
        m = re.search(pat, ua)
        if m:
            md.update(platform=plat, platformVersion=m.group(1))
            if arm:
                md["architecture"] = "arm"
            break
    else:
        m = re.search(r"Mac OS X (\d+(_\d+)?(_\d+)?)", ua)
        w = re.search(r"Windows\D+(\d+(\.\d+)?(\.\d+)?)", ua)
        if m:
            md.update(platform="macOS", platformVersion=m.group(1))
            if "Intel" not in ua:
                md["architecture"] = "arm"
        elif w:
            md.update(platform="Windows", platformVersion=w.group(1))
        elif "linux" in ua.lower():
            md["platform"] = "Linux"
    if "ARM" in ua:
        md["architecture"] = "arm"
    return md


def _is_shell(executable):
    """The Playwright headless shell (it takes --headless, not --headless=new)."""
    name = os.path.basename(executable).lower()
    return "headless-shell" in name or "headless_shell" in name


class Browser:
    """A launched Chromium-based browser. On Linux and macOS it is driven over --remote-debugging-pipe (one client);
    on Windows over the websocket port, where any number of clients (one websocket each) can attach. Threads need a
    client each (Connection is single-threaded). `profile` picks the command line: "site" (Playwright's SWITCHES) or
    "render" (RENDER_SWITCHES).
    The sandbox is on unless the browser only starts without it (`no_sandbox`, see start_browser). On POSIX its
    TMPDIR is `socket_dir`, a short folder of its own (new_socket_dir), removed by close() with the profile."""

    def __init__(self, executable, timeout=60, pipe=None, profile="site"):
        if profile not in PROFILES:
            raise ValueError(f"unknown browser profile {profile!r} (one of {', '.join(PROFILES)})")
        self.executable = executable
        self.profile = profile
        self._tmp = tempfile.mkdtemp(prefix=f"bi-{profile}-")
        self.socket_dir = None
        if pipe is None:  # BRAND_IDENTITY_CDP=websocket runs the Windows transport anywhere (tests, diagnosis)
            pipe = os.name == "posix" and os.environ.get("BRAND_IDENTITY_CDP", "").strip().lower() != "websocket"
        self.pipe = pipe
        self.clients = []
        self.created = {}    # target id -> the client that made it
        self.lock = threading.RLock()
        self._transport = None
        self.proc = self.main = None
        self._attempt = 0
        with _OPEN_LOCK:
            _OPEN.add(self)  # until close() is done: a close cut short (a second signal) is finished at atexit
        try:
            self.socket_dir = new_socket_dir()  # the browser's TMPDIR, removed by close()
            _, self.no_sandbox = start_browser(executable, lambda ns: self._start(ns, timeout))
        except BaseException:
            self.close()
            raise

    def _switches(self):
        if self.profile == "render":
            return ["--headless" if _is_shell(self.executable) else "--headless=new", *RENDER_SWITCHES]
        return SWITCHES

    def _start(self, no_sandbox, timeout):
        """One start: process, first client, Browser.getVersion. BrowserExited when the process dies on the way."""
        self._attempt += 1
        profile = os.path.join(self._tmp, f"profile-{self._attempt}")
        extra = ["--no-sandbox"] if no_sandbox else []
        timeout = min(timeout, 30)  # a start never waits longer, on either transport
        try:
            if self.pipe:
                self._start_pipe(profile, extra)
                self.ws_url = None
            else:
                # the browser socket path is line 2 of DevToolsActivePort: no HTTP request (and no proxy) involved
                self.proc = spawn([self.executable, *self._switches(), *extra, f"--user-data-dir={profile}",
                                   "--remote-debugging-port=0", "about:blank"], profile, env=browser_env(self.socket_dir))
                port, path = self._port(profile, timeout)
                self.ws_url = f"ws://127.0.0.1:{port}{path}"
            self.main = self.client(timeout)
            info = self.main.conn.call("Browser.getVersion", timeout=timeout)
        except Exception as exc:
            gone = False
            if self.proc is not None:
                try:
                    self.proc.wait(timeout=2)
                    gone = True
                except subprocess.TimeoutExpired:
                    pass
            err = exited(self.executable, self.proc, profile) if gone else None
            self._shutdown()
            if err:
                raise BrowserExited(str(err)) from exc
            raise
        self.version = info.get("product", "")
        self.user_agent = info.get("userAgent", "")
        self.platform = _platform(self.user_agent)

    def _start_pipe(self, profile, extra=()):
        to_chrome_r, to_chrome_w = os.pipe()
        from_chrome_r, from_chrome_w = os.pipe()

        def fds():  # in the child: our pipe ends become fds 3 and 4 (thread context: dup/dup2 only, see spawn)
            a, b = os.dup(to_chrome_r), os.dup(from_chrome_w)
            os.dup2(a, 3)
            os.dup2(b, 4)
            os.set_inheritable(3, True)
            os.set_inheritable(4, True)

        cmd = [self.executable, *self._switches(), *extra, f"--user-data-dir={profile}", "--remote-debugging-pipe",
               "--no-startup-window"]
        try:
            # POSIX, its own session: a signal to our process group (systemd, a harness killing the tree, Ctrl+C in a
            # terminal) does not stop the browser behind close(), whose helpers would still be writing the profile
            # after close() removed it. It still ends with us: Chrome exits when its pipe closes, even on SIGKILL.
            # (The websocket transport stays in our group: nothing would end it if we were killed.)
            self.proc = spawn(cmd, profile, preexec_fn=fds, close_fds=False, env=browser_env(self.socket_dir),
                              start_new_session=os.name == "posix")
        except BaseException:
            for fd in (to_chrome_w, from_chrome_r):
                os.close(fd)
            raise
        finally:
            os.close(to_chrome_r)
            os.close(from_chrome_w)
        self._transport = PipeTransport(from_chrome_r, to_chrome_w)

    def _port(self, profile, timeout):
        """(port, browser websocket path) from DevToolsActivePort."""
        port_file = os.path.join(profile, "DevToolsActivePort")
        deadline = time.monotonic() + min(timeout, 30)
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                raise exited(self.executable, self.proc, profile)
            try:
                with open(port_file, encoding="utf-8", errors="replace") as fh:
                    lines = fh.read().split()
            except OSError:  # Windows: Chrome still holds the file while writing it
                lines = []
            if len(lines) >= 2 and lines[0].isdigit() and lines[1].startswith("/devtools/browser/"):
                return int(lines[0]), lines[1]
            time.sleep(0.05)
        raise CDPError(f"{self.executable} did not open a DevTools port")

    def foreign(self, client):
        """Target ids made by other clients."""
        with self.lock:
            return {t for t, c in self.created.items() if c is not client}

    def client(self, timeout=60):
        """A new client. Over the pipe there is exactly one; use another Browser for parallel work."""
        if self.pipe and self.clients:
            raise CDPError("a pipe-driven browser has a single client")
        c = Client(self, timeout)
        self.clients.append(c)
        return c

    def alive(self):
        """The process runs and its DevTools connection still works. Both: on Windows poll() can report a killed
        browser as running for a moment after its socket was reset."""
        return (self.proc is not None and self.proc.poll() is None and self.main is not None
                and not getattr(self.main.conn.ws, "closed", False))

    def new_page(self, **opts):
        return self.main.new_page(**opts)

    def _shutdown(self):
        """Close every client and stop the process (the temp folder stays for another start)."""
        main, self.main = self.main, None
        if main and self.proc is not None:
            with contextlib.suppress(Exception):
                main.conn.send("Browser.close")
                deadline = time.monotonic() + 5
                while self.proc.poll() is None and time.monotonic() < deadline:
                    main.conn.pump(0.05)
        for c in self.clients:
            with contextlib.suppress(Exception):
                c.conn.close()
        self.clients = []
        if self._transport is not None:
            self._transport.close()
            self._transport = None
        proc = self.proc  # forgotten only once stopped: a close cut short here is finished by the next one
        if proc is not None and proc.poll() is None:
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                pass
            _stop(proc)
        self.proc = None

    def close(self):
        """Stop the browser and remove its profile and socket folders. The browser stays in the process's open list
        until this is done, so a close cut short is done again by the atexit hook (close_open)."""
        self._shutdown()
        if self.socket_dir:
            shutil.rmtree(self.socket_dir, ignore_errors=True)
        for _ in range(10):
            shutil.rmtree(self._tmp, ignore_errors=True)
            if not os.path.exists(self._tmp):
                break
            time.sleep(0.3)
        with _OPEN_LOCK:
            _OPEN.discard(self)


_OPEN = set()  # every Browser started in this process whose close() has not finished
_OPEN_LOCK = threading.Lock()


def close_open():
    """Close every browser still open (atexit): the site tool's, or any whose close a second signal cut short."""
    with _OPEN_LOCK:
        left = list(_OPEN)
    for b in left:
        with contextlib.suppress(Exception):
            b.close()


class Client:
    """One websocket to the browser; makes pages (each in its own incognito context unless context=False).

    Like Playwright, new pages are auto-attached paused (Target.setAutoAttach, waitForDebuggerOnStart) so every
    emulation is in place before their first document; pages made by another client are let go at once.

    Every client is auto-attached to every new page, and Chrome holds a new page's navigations until each of them
    has let it go. So a client must keep reading its socket while other clients work (`idle`), or be closed
    (`close`): a client nobody pumps stalls every later page of the other clients (page.goto times out)."""

    def __init__(self, browser, timeout=60):
        self.browser = browser
        self.conn = Connection(browser._transport if browser.pipe else browser.ws_url)
        self.attached = {}   # target id -> session id
        self.mine = set()    # target ids this client created
        self.conn.on("Target.attachedToTarget", self._on_attached)
        self.conn.call("Target.setAutoAttach", {"autoAttach": True, "waitForDebuggerOnStart": True, "flatten": True},
                       timeout=timeout)

    def _on_attached(self, p, _session):
        info, sid = p.get("targetInfo") or {}, p.get("sessionId")
        tid = info.get("targetId")
        if info.get("type") == "page" and (tid in self.mine or not info.get("browserContextId")
                                            or tid not in self.browser.foreign(self)):
            self.attached[tid] = sid
            return
        self.conn.send("Runtime.runIfWaitingForDebugger", session=sid)
        self.conn.send("Target.detachFromTarget", {"sessionId": sid})

    def idle(self, until, step=0.1):
        """Keep answering the browser (letting other clients' new pages go) until until() is true."""
        while not until():
            self.conn.pump(step)

    def close(self):
        """Disconnect a websocket client (not the browser's main client); Chrome drops its auto-attachments."""
        if self.browser.pipe or self is self.browser.main:
            raise CDPError("only an extra websocket client can be closed")
        with self.browser.lock:
            for tid in [t for t, c in self.browser.created.items() if c is self]:
                del self.browser.created[tid]
        if self in self.browser.clients:
            self.browser.clients.remove(self)
        self.conn.close()

    def new_page(self, viewport=(1280, 720), device_scale_factor=1, mobile=False, has_touch=False, user_agent=None,
                 color_scheme="light", reduced_motion="reduce", locale="en-US", bypass_csp=True,
                 ignore_https_errors=False, context=True, plain=False):
        """A page in its own browser context (unless context=False), set up before its first document. A plain page
        (the render path) also gets its own window and emulates only the viewport, the device scale, mobile and a
        given color_scheme (None: none): no locale, font families, CSP bypass, reduced motion or user agent, and no
        network or frame tracking (goto, wait_for_load_state and screenshot are for site pages; a plain page has
        eval and call, and records each loader id whose load event fired in `_loads`: render_png's page steps)."""
        ctx = None
        if context:
            ctx = self.conn.call("Target.createBrowserContext", {"disposeOnDetach": True})["browserContextId"]
            self.conn.try_call("Browser.setDownloadBehavior", {"behavior": "deny", "browserContextId": ctx,
                                                               "eventsEnabled": True})
        page = Page(self, ctx, dict(viewport=viewport, device_scale_factor=device_scale_factor, mobile=mobile,
                                    has_touch=has_touch, user_agent=user_agent, color_scheme=color_scheme,
                                    reduced_motion=reduced_motion, locale=locale, bypass_csp=bypass_csp,
                                    ignore_https_errors=ignore_https_errors, plain=bool(plain)))
        params = {"url": "about:blank"}
        if ctx:
            params["browserContextId"] = ctx
        if plain:
            params["newWindow"] = True
        try:
            with self.browser.lock:
                tid = self.conn.call("Target.createTarget", params)["targetId"]
                self.mine.add(tid)
                self.browser.created[tid] = self
            page.target_id = tid
            if not self.conn.wait(lambda: tid in self.attached, 30):
                raise CDPError("the new page did not attach")
            page._attach(self.attached.pop(tid))
            page._initialize()
        except Exception:  # a crash, an error reply, a time-out: no caller gets this page to close, so close it here
            with contextlib.suppress(Exception):
                page.close()
            tid = getattr(page, "target_id", None)
            self.mine.discard(tid)
            with self.browser.lock:
                self.browser.created.pop(tid, None)
            raise
        return page


def launch(executable=None, profile="site", timeout=60):
    """Launch the first browser that starts with `profile` (PROFILES): `executable` alone, else candidates() in order
    (first_that_starts). Returns (Browser or None, [error line per browser that did not start])."""
    browser, _exe, errors = first_that_starts(lambda exe: Browser(exe, timeout, profile=profile), executable)
    return browser, errors


def check(executable=None, timeout=20):
    """Really start the browser (render profile), open a plain about:blank page and close it: the `check` command.
    `executable` alone, else each candidate in order until one works. Returns {"browser", "ok", "no_sandbox",
    "seconds", "error", "tried": [{"browser", "ok", "error"}]}: "browser" is the first that works, else the first
    tried; "seconds" its start; "tried" every candidate in order."""
    cands = [executable] if executable else candidates()
    out = {"browser": cands[0] if cands else None, "ok": False, "no_sandbox": False, "seconds": 0.0, "error": None,
           "tried": []}
    if not cands:
        out["error"] = no_browser()
        return out
    took = [0.0]

    def one(exe):
        t0 = time.monotonic()
        b = Browser(exe, timeout, profile="render")
        try:
            href = b.new_page(viewport=(800, 600), color_scheme=None, plain=True).eval("location.href", timeout)
            if href != "about:blank":
                raise RuntimeError(f"the start page is {href!r}, not about:blank")
        finally:
            b.close()
        took[0] = time.monotonic() - t0
        return b.no_sandbox

    no_sandbox, exe, errors = first_that_starts(one, cands=cands)
    for c, line in zip(cands, errors):  # errors come in candidate order, all before the one that started
        reason = line[len(c) + 2:] if line.startswith(c + ": ") else line
        out["tried"].append({"browser": c, "ok": False, "error": reason})
    if exe:
        out.update(browser=exe, ok=True, no_sandbox=no_sandbox, seconds=round(took[0], 1))
        out["tried"].append({"browser": exe, "ok": True, "error": None})
    else:
        out["error"] = out["tried"][0]["error"] if out["tried"] else no_browser()
    return out


# ----------------------------------------------------------------------------- the render session

class RenderSession:
    """The process's render-profile browser (session()). Callers take `lock` and draw in page(): a plain page in its
    own browser context and window, closed with its context afterwards, so nothing one page loaded is seen by the
    next. `restarted`: this browser replaced one that died (it is not replaced a second time)."""

    def __init__(self, browser, restarted=False):
        self.browser = browser
        self.restarted = restarted
        self.lock = threading.RLock()

    @property
    def executable(self):
        return self.browser.executable

    def alive(self):
        """Browser.alive() of this session's browser."""
        return self.browser.alive()

    @contextlib.contextmanager
    def page(self, width, height, scale=1.0, mobile=False, color_scheme=None):
        """A plain width x height page (x scale); its target and browser context are closed on exit. CDPError when
        this session's browser is gone (closed or replaced while the caller waited on `lock`): the caller's next
        attempt calls session() again and gets the replacement."""
        b = self.browser
        if b.main is None or not self.alive():
            raise CDPError(f"the render session's browser is gone ({self.executable})")
        p = b.new_page(viewport=(width, height), device_scale_factor=scale, mobile=bool(mobile),
                       color_scheme=color_scheme, plain=True)
        try:
            yield p
            self.restarted = False  # a good page: a later death may be restarted again (long-lived processes)
        finally:
            p.close()
            p.client.mine.discard(p.target_id)
            with b.lock:
                b.created.pop(p.target_id, None)

    def close(self, wait=30):
        """Close the browser, after the caller in `lock` (if any) is done or `wait` seconds have passed."""
        got = self.lock.acquire(timeout=wait)
        try:
            self.browser.close()
        finally:
            if got:
                self.lock.release()


_SESSION = None  # the live RenderSession of this process
_SESSION_LOCK = threading.Lock()  # held by session(), close_sessions() and a prestart() while it starts and warms
_CANCEL = threading.Event()  # set by close_sessions() while it waits: a prestart() in progress stops at its next step
WARM_SIZE = (64, 64)  # the blank page prestart() screenshots


def session_off():
    """BRAND_IDENTITY_SESSION=off: a browser per call instead of the process's render session (diagnosis)."""
    return os.environ.get("BRAND_IDENTITY_SESSION", "").strip().lower() == "off"


def session(executable=None):
    """The render session of this process, started on first use (render profile; `executable` alone, else the first
    candidate that starts). The candidates are read again on every call: none raises RuntimeError(no_browser()); a
    live session whose browser is no longer listed is closed and replaced. A browser that died is started again once
    (the same executable); when the replacement dies too before it drew a page, CDPError until close_sessions().
    Waits for a prestart() in progress."""
    with _SESSION_LOCK:
        return _session(executable)


class _Cancelled(Exception):
    """close_sessions() asked a prestart() to stop (not a RuntimeError: first_that_starts does not go on with it)."""


def _start_render(exe):
    """A render-profile Browser for the session."""
    return Browser(exe, profile="render")


def _start_unless_cancelled(exe):
    """prestart()'s _start_render: _Cancelled first when close_sessions() is waiting."""
    if _CANCEL.is_set():
        raise _Cancelled
    return _start_render(exe)


def _session(executable, start=_start_render):
    """session() with _SESSION_LOCK held. A session is forgotten only after it is closed (an interrupted close is
    finished by the next call or by atexit)."""
    global _SESSION
    cands = [executable] if executable else candidates()
    live = _SESSION
    if live is not None and os.path.realpath(live.executable) not in {os.path.realpath(c) for c in cands}:
        live.close()
        _SESSION = live = None
    if not cands:
        raise RuntimeError(no_browser())
    if live is not None:
        if live.alive():
            return live
        if live.restarted:
            raise CDPError(f"the render browser died again ({live.executable}); it is not started a third time")
        live.close()
        _SESSION = None
        cands = [live.executable]
    browser, _exe, errors = first_that_starts(start, cands=cands)
    if browser is None:
        raise RuntimeError("no browser started: " + "; ".join(errors))
    _SESSION = RenderSession(browser, restarted=live is not None)
    return _SESSION


def reopen_session(executable):
    """Close the render session and start its browser (`executable`) again: a page of it crashed (TargetCrashed), and
    the second attempt draws with the same browser in a fresh process. Nothing when the session is gone or runs
    another browser. RuntimeError when the browser does not start again."""
    global _SESSION
    with _SESSION_LOCK:
        live = _SESSION
        if live is None or os.path.realpath(live.executable) != os.path.realpath(executable):
            return
        live.close()
        _SESSION = None
        browser, _exe, errors = first_that_starts(_start_render, cands=[live.executable])
        if browser is None:
            raise RuntimeError("no browser started: " + "; ".join(errors))
        _SESSION = RenderSession(browser, restarted=live.restarted)


def prestart(executable=None):
    """Start the render session in the background and warm it with a screenshot of a blank page (a fresh browser's
    first screenshot is the slow one), so it is ready when the first render comes. The thread holds the session
    lock until it is done: the next session() waits for it. A failure is silent; the next session() tries again and
    gives the error (a candidate that exited during start-up is not started again in this process).
    Nothing with BRAND_IDENTITY_SESSION=off."""
    if session_off():
        return
    holding = threading.Event()

    def warm():
        with _SESSION_LOCK:
            holding.set()
            try:
                s = _session(executable, _start_unless_cancelled)  # a waiting close_sessions() ends the walk
                if _CANCEL.is_set():
                    return  # and the warm-up screenshot
                with s.lock, s.page(*WARM_SIZE) as p:
                    p.call("Page.captureScreenshot", {"format": "png", "fromSurface": True}, 30)
            except Exception:  # noqa: BLE001 - silent by design: the next session() reports (_Cancelled too)
                pass
    threading.Thread(target=warm, name="browserlib-prestart", daemon=True).start()
    holding.wait()


def close_sessions():
    """Close the render session, if any (end of a command, atexit; again is a no-op). Waits for a prestart() in
    progress. The session is forgotten only once it is closed, so a close cut short (a second Ctrl+C) is done again
    at atexit. A prestart() in progress stops at its next candidate or before its warm-up screenshot; the one
    browser it is starting is waited for."""
    global _SESSION
    _CANCEL.set()
    try:
        with _SESSION_LOCK:
            if _SESSION is not None:
                _SESSION.close()
                _SESSION = None
    finally:
        _CANCEL.clear()


atexit.register(close_open)  # registered first, so it runs after close_sessions (atexit is last-in, first-out)
atexit.register(close_sessions)


# ----------------------------------------------------------------------------- frames and network idle

class _Frame:
    def __init__(self, page, fid, parent):
        self.page, self.id, self.parent = page, fid, parent
        self.children = set()
        self.url = ""
        self.document = None
        self.fired = {"commit"}
        self.early = {}      # loader id -> lifecycle events that arrived before that document's frameNavigated
        self.inflight = set()
        self.timer = None
        self.idle_self = False
        self.detached = False
        if parent:
            parent.children.add(self)
        self.start_idle_timer()

    def start_idle_timer(self):
        if self.timer and self.timer[3]:
            return
        if "networkidle" in self.fired or self.detached:
            return
        self.timer = self.page.conn.add_timer(IDLE_MS / 1000, self._idle)

    def _idle(self):
        self.timer = None
        self.idle_self = True
        self.page.main_frame_recalc()

    def stop_idle_timer(self):
        Connection.cancel_timer(self.timer)
        self.timer = None
        self.idle_self = False

    def recalc(self, allows_removing=None):
        idle = self.idle_self
        for c in list(self.children):
            c.recalc(allows_removing)
            if "networkidle" not in c.fired:
                idle = False
        if idle and "networkidle" not in self.fired:
            self.fired.add("networkidle")
        if allows_removing is not self and "networkidle" in self.fired and not idle:
            self.fired.discard("networkidle")

    def lifecycle(self, event):
        if event in self.fired:
            return
        self.fired.add(event)
        self.page.main_frame_recalc()

    def clear_lifecycle(self):
        self.fired.clear()
        keep = {r for r in self.inflight if self.page.requests.get(r, {}).get("document") == self.document}
        self.inflight = keep
        self.stop_idle_timer()
        if not self.inflight:
            self.start_idle_timer()
        self.page.main_frame_recalc(self)
        self.lifecycle("commit")
        for event in self.early.pop(self.document, ()):  # the new document's events that came first
            self.lifecycle(event)
        self.early.clear()


# ----------------------------------------------------------------------------- page

class Page:
    def __init__(self, client, context, opts):
        self.client, self.conn, self.context, self.opts = client, client.conn, context, opts
        self.browser = client.browser
        self.session = None
        self.target_id = None
        self.frames = {}
        self.main_frame = None
        self.contexts = {}           # (session, context id) -> (frame id, world)
        self.requests = {}           # request id -> {frame, type, document, url}
        self.responses = {}          # request id -> {status, headers, url, type}
        self.finished = set()
        self.failures = {}           # request id -> errorText
        self.sessions = {}           # session -> "page" | "iframe" | "worker"
        self.worker_frame = {}       # worker session -> frame id its requests count for
        self.styles = {}             # request id -> session, OK stylesheet responses not read yet
        self.style_texts = None      # list once collect_stylesheets() is on: bodies in the order they were read
        self.route = None            # callable(css text, url) -> css text, for stylesheets
        self.media = {"color_scheme": opts["color_scheme"], "reduced_motion": opts["reduced_motion"]}
        self.lifecycle_log = []      # last main-frame lifecycle events as (loader id prefix, name), for diagnosis
        self.closed = False
        self.plain = bool(opts.get("plain"))  # Client.new_page(plain=True): the render path's page

    # -- set-up (Playwright FrameSession._initialize)
    def _attach(self, session):
        self.session = session
        self.sessions[session] = "page"
        self.conn.on("Inspector.targetCrashed", lambda _p, s: self.conn.crashed.add(s), session)
        if self.plain:
            self._loads = set()  # loader ids whose load event fired
            self.conn.on("Page.lifecycleEvent",
                         lambda p, _s: p.get("name") == "load" and self._loads.add(p.get("loaderId")), session)
        else:
            self._listen(session)

    def _listen(self, s):
        on = self.conn.on
        on("Page.frameAttached", lambda p, _s: self._frame_attached(p.get("frameId"), p.get("parentFrameId")), s)
        on("Page.frameNavigated", lambda p, _s: self._frame_navigated(p.get("frame") or {}), s)
        on("Page.frameDetached", lambda p, _s: self._frame_detached(p.get("frameId"), p.get("reason")), s)
        on("Page.lifecycleEvent", lambda p, _s: self._lifecycle(p), s)
        on("Runtime.executionContextCreated", lambda p, ss: self._context_created(ss, p.get("context") or {}), s)
        on("Runtime.executionContextDestroyed", lambda p, ss: self.contexts.pop((ss, p.get("executionContextId")), None), s)
        on("Runtime.executionContextsCleared", lambda p, ss: self._contexts_cleared(ss), s)
        on("Network.requestWillBeSent", lambda p, ss: self._request(ss, p), s)
        on("Network.responseReceived", lambda p, ss: self._response(ss, p), s)
        on("Network.loadingFinished", lambda p, ss: self._finished(ss, p, True), s)
        on("Network.loadingFailed", lambda p, ss: self._finished(ss, p, False), s)
        on("Fetch.requestPaused", lambda p, ss: self.conn.defer(lambda: self._paused(ss, p)), s)
        on("Target.attachedToTarget", lambda p, ss: self._child_attached(ss, p), s)
        on("Target.detachedFromTarget", lambda p, ss: self._child_detached(p.get("sessionId")), s)

    def _setup_frame_session(self, s, main, window_id=None):
        """The calls of Playwright's FrameSession._initialize, in its order, sent together; the target runs once they
        are queued (it was created paused)."""
        o, c = self.opts, self.conn
        calls = [("Page.enable", {}), ("Page.getFrameTree", {}), ("Log.enable", {}),
                 ("Page.setLifecycleEventsEnabled", {"enabled": True}), ("Runtime.enable", {}),
                 ("Page.addScriptToEvaluateOnNewDocument", {"source": "", "worldName": UTILITY_WORLD}),
                 ("Network.enable", {})]
        if self.route:
            calls += [("Network.setCacheDisabled", {"cacheDisabled": True}),
                      ("Fetch.enable", {"patterns": [{"resourceType": "Stylesheet", "requestStage": "Response"}]})]
        calls.append(("Target.setAutoAttach", {"autoAttach": True, "waitForDebuggerOnStart": True, "flatten": True}))
        if main:
            calls.append(("Emulation.setFocusEmulationEnabled", {"enabled": True}))
        if o["bypass_csp"]:
            calls.append(("Page.setBypassCSP", {"enabled": True}))
        if o["ignore_https_errors"]:
            calls.append(("Security.setIgnoreCertificateErrors", {"ignore": True}))
        if main:
            w, h = o["viewport"]
            mobile = bool(o["mobile"])
            if window_id is not None:  # the headless window takes the viewport size first
                calls.append(("Browser.setWindowBounds", {"windowId": window_id, "bounds": {"width": w, "height": h}}))
            calls.append(("Emulation.setDeviceMetricsOverride", {
                "mobile": mobile, "width": w, "height": h, "screenWidth": w, "screenHeight": h,
                "deviceScaleFactor": o["device_scale_factor"] or 1,
                "screenOrientation": ({"angle": 90, "type": "landscapePrimary"} if w > h else
                                      {"angle": 0, "type": "portraitPrimary"}) if mobile else
                {"angle": 0, "type": "landscapePrimary"}}))
        if o["has_touch"]:
            calls.append(("Emulation.setTouchEmulationEnabled", {"enabled": True}))
        if o["user_agent"] or o["locale"]:
            ua = {"userAgent": o["user_agent"] or "", "acceptLanguage": o["locale"]}
            if o["user_agent"]:
                ua["userAgentMetadata"] = ua_metadata(o["user_agent"], o["mobile"])
            calls.append(("Emulation.setUserAgentOverride", ua))
        if o["locale"]:
            calls.append(("Emulation.setLocaleOverride", {"locale": o["locale"]}))
        calls.append(("Page.setFontFamilies", FONT_FAMILIES[self.browser.platform]))
        calls.append(("Emulation.setEmulatedMedia", self._media_params()))
        calls.append(("Runtime.runIfWaitingForDebugger", {}))
        ids = [(m, c.send(m, p, s)) for m, p in calls]
        for k, (m, i) in enumerate(ids):
            c.wait(lambda: i in c.replies or s in c.crashed, 30)
            if s in c.crashed:  # a page that crashes while it is set up (issue #8): no reply comes, stop at once
                for _m, j in ids[k:]:  # the replies before this one were already taken
                    c.abandon(j)
                c.check_crashed(s, m)
            msg = c.replies.pop(i, {})
            if m == "Page.getFrameTree" and "result" in msg:
                self._frame_tree(msg["result"]["frameTree"], s)
                for fid in self._tree_ids(msg["result"]["frameTree"]):
                    c.send("Page.createIsolatedWorld", {"frameId": fid, "grantUniveralAccess": True,
                                                        "worldName": UTILITY_WORLD}, s)

    @classmethod
    def _tree_ids(cls, tree):
        yield (tree.get("frame") or {}).get("id")
        for ch in tree.get("childFrames") or []:
            yield from cls._tree_ids(ch)

    def _media_params(self):
        return {"media": "", "features": [
            {"name": "prefers-color-scheme", "value": self.media["color_scheme"] or ""},
            {"name": "prefers-reduced-motion", "value": self.media["reduced_motion"] or ""},
            {"name": "forced-colors", "value": "none"}, {"name": "prefers-contrast", "value": "no-preference"}]}

    def _initialize(self):
        if self.plain:
            self._setup_plain()
            return
        win = self.conn.try_call("Browser.getWindowForTarget", session=self.session) or {}
        self._setup_frame_session(self.session, True, win.get("windowId"))

    def _setup_plain(self):
        """A plain page: the device metrics and a given prefers-color-scheme, then let it run."""
        o = self.opts
        w, h = o["viewport"]
        calls = [("Page.enable", {}), ("Page.setLifecycleEventsEnabled", {"enabled": True}),
                 ("Emulation.setDeviceMetricsOverride", {"width": w, "height": h,
                                                         "deviceScaleFactor": o["device_scale_factor"],
                                                         "mobile": bool(o["mobile"])})]
        if o["color_scheme"]:
            calls.append(("Emulation.setEmulatedMedia",
                          {"features": [{"name": "prefers-color-scheme", "value": o["color_scheme"]}]}))
        calls.append(("Runtime.runIfWaitingForDebugger", {}))
        for method, params in calls:
            self.call(method, params, 30)

    # -- plain pages (the render path): raw protocol calls on the page's session
    def call(self, method, params=None, timeout=60):
        """A protocol call on this page's session."""
        return self.conn.call(method, params, self.session, timeout)

    def eval(self, expression, timeout=30):
        """Runtime.evaluate of an expression in the main frame, promises awaited; its value (None when it threw)."""
        r = self.call("Runtime.evaluate", {"expression": expression, "awaitPromise": True, "returnByValue": True},
                      timeout)
        return r.get("result", {}).get("value")

    def _frame_tree(self, tree, session):
        fr = tree.get("frame") or {}
        self._frame_attached(fr.get("id"), fr.get("parentId"))
        f = self.frames.get(fr.get("id"))
        if f and session == self.session and not fr.get("parentId"):
            self.main_frame = f
        if f:
            f.url = (fr.get("url") or "") + (fr.get("urlFragment") or "")
            f.document = fr.get("loaderId")
        for child in tree.get("childFrames") or []:
            self._frame_tree(child, session)

    def _child_attached(self, parent_session, p):
        info, sid = p.get("targetInfo") or {}, p.get("sessionId")
        kind = info.get("type")
        if kind == "iframe":
            fid = info.get("targetId")
            if fid not in self.frames and info.get("parentFrameId") in self.frames:
                self._frame_attached(fid, info["parentFrameId"])
            f = self.frames.get(fid)
            if f:
                for ch in list(f.children):
                    self._remove_frame(ch)
            self.sessions[sid] = "iframe"
            self._listen(sid)
            self.conn.defer(lambda: self._setup_frame_session(sid, False))
            return
        if kind == "worker":
            self.sessions[sid] = "worker"
            self.worker_frame[sid] = info.get("parentFrameId") or (self.main_frame.id if self.main_frame else None)
            self._listen(sid)
            self.conn.send("Runtime.enable", session=sid)
            self.conn.send("Network.enable", session=sid)
            if self.route:
                self.conn.send("Network.setCacheDisabled", {"cacheDisabled": True}, sid)
            self.conn.send("Runtime.runIfWaitingForDebugger", session=sid)
            self.conn.send("Target.setAutoAttach", {"autoAttach": True, "waitForDebuggerOnStart": True, "flatten": True}, sid)
            return
        self.conn.send("Target.detachFromTarget", {"sessionId": sid}, parent_session)

    def _child_detached(self, sid):
        self.sessions.pop(sid, None)
        self.conn.off_session(sid)

    # -- frames
    def _frame_attached(self, fid, parent_id):
        if not fid or fid in self.frames:
            return
        parent = self.frames.get(parent_id) if parent_id else None
        self.frames[fid] = _Frame(self, fid, parent)
        if parent is None and self.main_frame is None:
            self.main_frame = self.frames[fid]

    def _frame_navigated(self, fr):
        fid = fr.get("id")
        if fid not in self.frames:
            self._frame_attached(fid, fr.get("parentId"))
        f = self.frames[fid]
        for ch in list(f.children):
            self._remove_frame(ch)
        f.url = (fr.get("url") or "") + (fr.get("urlFragment") or "")
        f.document = fr.get("loaderId")
        f.clear_lifecycle()

    def _frame_detached(self, fid, reason):
        if reason == "swap":  # the frame moves to its own process (an iframe session); it is still there
            return
        f = self.frames.get(fid)
        if f:
            self._remove_frame(f)
            self.main_frame_recalc()

    def _remove_frame(self, f):
        for ch in list(f.children):
            self._remove_frame(ch)
        f.detached = True
        f.stop_idle_timer()
        if f.parent:
            f.parent.children.discard(f)
        self.frames.pop(f.id, None)

    def _lifecycle(self, p):
        f = self.frames.get(p.get("frameId"))
        name, loader = p.get("name"), p.get("loaderId")
        if f is not None and f is self.main_frame and loader:
            self.lifecycle_log.append((loader[:8], name))
            del self.lifecycle_log[:-12]
        if f and name in ("load", "DOMContentLoaded"):
            event = "load" if name == "load" else "domcontentloaded"
            f.lifecycle(event)
            if loader and f.document and loader != f.document:
                # for a document not committed yet (its frameNavigated comes later and clears the events): kept
                # and replayed at its commit, so the order of the two messages cannot stall goto()
                f.early.setdefault(loader, []).append(event)

    def main_frame_recalc(self, allows_removing=None):
        if self.main_frame:
            self.main_frame.recalc(allows_removing)

    # -- execution contexts
    def _context_created(self, session, ctx):
        aux = ctx.get("auxData") or {}
        world = "main" if aux.get("isDefault") else ("utility" if ctx.get("name") == UTILITY_WORLD else None)
        if world:
            self.contexts[(session, ctx.get("id"))] = (aux.get("frameId"), world)

    def _contexts_cleared(self, session):
        for key in [k for k in self.contexts if k[0] == session]:
            del self.contexts[key]

    def _context_id(self, frame_id, world):
        for (s, cid), (fid, w) in self.contexts.items():
            if fid == frame_id and w == world:
                return s, cid
        return None, None

    # -- network
    def _request(self, session, p):
        rid = p.get("requestId")
        if session in self.worker_frame:
            fid = self.worker_frame[session]
        else:
            fid = p.get("frameId")
        url = (p.get("request") or {}).get("url", "")
        if rid in self.requests and p.get("redirectResponse"):
            self._done(rid)  # a redirect ends one request and starts the next (Playwright counts both)
        nav = rid == p.get("loaderId") and p.get("type") == "Document"
        self.requests[rid] = {"frame": fid, "type": p.get("type"), "document": p.get("loaderId") if nav else None,
                              "url": url, "session": session}
        self.finished.discard(rid)
        if url.endswith("/favicon.ico") or p.get("type") == "EventSource":
            return
        f = self.frames.get(fid)
        if f:
            f.inflight.add(rid)
            if len(f.inflight) == 1:
                f.stop_idle_timer()

    def _response(self, session, p):
        r = p.get("response") or {}
        rid = p.get("requestId")
        self.responses[rid] = {"status": r.get("status"), "headers": r.get("headers") or {}, "url": r.get("url"),
                               "type": p.get("type"), "session": session}
        status = r.get("status") or 0
        if self.style_texts is not None and p.get("type") == "Stylesheet" and (status == 0 or 200 <= status <= 299):
            self.styles[rid] = session

    def _finished(self, session, p, ok):
        rid = p.get("requestId")
        if ok:
            self.finished.add(rid)
        else:
            self.failures[rid] = p.get("errorText") or "net::ERR_FAILED"
        self._done(rid)
        if rid in self.styles:  # page.on('response') + response.text(): the body is read as soon as it is complete
            sess = self.styles.pop(rid)
            if ok:
                self.conn.defer(lambda: self._read_style(sess, rid))

    def _read_style(self, session, rid):
        r = self.conn.try_call("Network.getResponseBody", {"requestId": rid}, session, 30)
        if r is not None and self.style_texts is not None:
            self.style_texts.append(base64.b64decode(r["body"]).decode("utf-8", errors="replace")
                                    if r.get("base64Encoded") else r["body"])

    def _done(self, rid):
        req = self.requests.get(rid)
        if not req:
            return
        f = self.frames.get(req["frame"])
        if f and rid in f.inflight:
            f.inflight.discard(rid)
            if not f.inflight:
                f.start_idle_timer()

    def _paused(self, session, p):
        """Fetch.requestPaused at the response stage for a stylesheet: rewrite its text and fulfil, or let it go."""
        rid = p["requestId"]
        status = p.get("responseStatusCode") or 0
        headers = p.get("responseHeaders") or []
        if not self.route or p.get("responseErrorReason") or 300 <= status < 400:
            self.conn.try_call("Fetch.continueRequest", {"requestId": rid}, session)
            return
        try:
            body = self.conn.call("Fetch.getResponseBody", {"requestId": rid}, session, 60)
            raw = base64.b64decode(body["body"]) if body.get("base64Encoded") else body["body"].encode("utf-8")
            text = self.route(raw.decode("utf-8", errors="replace"), (p.get("request") or {}).get("url", ""))
        except Exception:  # noqa: BLE001 - as route.fetch() failing: the original response goes through
            self.conn.try_call("Fetch.continueRequest", {"requestId": rid}, session)
            return
        out = [h for h in headers if h.get("name", "").lower() not in ("content-type", "content-length",
                                                                         "content-encoding")]
        out.append({"name": "content-type", "value": "text/css; charset=utf-8"})
        self.conn.try_call("Fetch.fulfillRequest", {"requestId": rid, "responseCode": status or 200,
                                                    "responseHeaders": out,
                                                    "body": base64.b64encode(text.encode("utf-8")).decode("ascii")},
                           session)

    def route_stylesheets(self, rewrite):
        """Rewrite every stylesheet response with rewrite(css_text, url) -> css_text before the page reads it
        (call before goto). The HTTP cache is off while routing, as with Playwright's page.route."""
        self.route = rewrite
        for s, kind in list(self.sessions.items()):
            if kind == "worker":
                continue
            self.conn.call("Network.setCacheDisabled", {"cacheDisabled": True}, s)
            self.conn.call("Fetch.enable", {"patterns": [{"resourceType": "Stylesheet", "requestStage": "Response"}]}, s)

    def collect_stylesheets(self):
        """Start reading the body of every OK stylesheet response as it completes (call before goto)."""
        self.style_texts = []

    def stylesheet_texts(self):
        """Bodies read so far (collect_stylesheets), in the order they were read; reads still queued run first."""
        self.conn.pump(0)
        return list(self.style_texts or [])

    # -- navigation
    def url(self):
        return self.main_frame.url if self.main_frame else ""

    def goto(self, url, timeout=45):
        """Navigate and wait for DOMContentLoaded of the new document; returns its final response
        {status, headers, url} or None. Errors read like Playwright's."""
        deadline = time.monotonic() + timeout
        main = self.main_frame
        before = main.document  # taken before the call: a commit that arrives ahead of the reply still counts
        timed_out = f"page.goto: Timeout {int(timeout * 1000)}ms exceeded."
        try:
            r = self.conn.call("Page.navigate", {"url": url, "frameId": main.id,
                                                 "referrerPolicy": "unsafeUrl"}, self.session, timeout)
        except TargetCrashed:
            raise
        except CDPError as exc:
            if "timed out" in str(exc):
                raise self._timeout(timed_out, "no reply to Page.navigate", None) from None
            raise NavigationError(f"page.goto: {exc}") from None
        # a crash is not a navigation error: call() raises TargetCrashed when the crash came with the reply
        if r.get("errorText"):
            raise NavigationError(f"page.goto: {r['errorText']} at {url}")
        loader = r.get("loaderId")
        if loader:  # the first new document decides (Playwright: else "interrupted by another navigation")
            ok = self._wait(lambda: main.document != before or loader in self.failures,
                            max(0.0, deadline - time.monotonic()), "page.goto")
            if not ok:
                raise self._timeout(timed_out, "the new document never committed", loader)
            if main.document == before and loader in self.failures:
                raise NavigationError(f"page.goto: {self.failures[loader]}")
            if main.document != loader:
                raise NavigationError(f'page.goto: Navigation to "{url}" is interrupted by another navigation '
                                      f'(navigation-interrupted)', code="navigation-interrupted", page_url=main.url)
        if not self._wait(lambda: "domcontentloaded" in self.main_frame.fired,
                          max(0.0, deadline - time.monotonic()), "page.goto"):
            raise self._timeout(timed_out, "committed, no DOMContentLoaded", loader)
        resp = self.responses.get(loader) if loader else None
        return dict(resp) if resp else None

    def _timeout(self, message, step, loader):
        main = self.main_frame
        return NavigationError(message, self._stall(step, loader), code="navigation-timeout",
                               page_url=main.url if main else None)

    def _stall(self, step, loader):
        """One line on where a navigation stopped, for the timeout's `detail` (the frame's URL is not in it: that is
        the page's, in the error's page_url)."""
        main = self.main_frame
        req = self.requests.get(loader) if loader else None
        resp = self.responses.get(loader) if loader else None
        doc = ("no document request" if not loader else
               f"document {loader[:8]} " + ("failed " + self.failures[loader] if loader in self.failures else
                                            f"response {resp.get('status')}" if resp else
                                            "requested, no response" if req else "not requested"))
        events = " ".join(f"{lid}:{name}" for lid, name in self.lifecycle_log) or "none"
        return (f"{step}; {doc}; main frame (document "
                f"{(main.document or '')[:8] if main else '?'}, fired {sorted(main.fired) if main else []}); "
                f"lifecycle {events}; transport {'pipe' if self.browser.pipe else 'websocket'}")

    def wait_for_load_state(self, state, timeout):
        key = {"networkidle": "networkidle", "load": "load", "domcontentloaded": "domcontentloaded"}[state]
        return self._wait(lambda: self.main_frame is not None and key in self.main_frame.fired, timeout,
                          "page.waitForLoadState")

    def _wait(self, predicate, timeout, what):
        """conn.wait(predicate, timeout), cut short by TargetCrashed when this page crashes meanwhile."""
        ok = self.conn.wait(lambda: predicate() or self.session in self.conn.crashed, timeout)
        self.conn.check_crashed(self.session, what)
        return ok

    def wait_for_timeout(self, ms):
        self.conn.sleep(ms / 1000)

    # -- evaluation
    def evaluate(self, fn_source, arg=None, timeout=180, world="main", frame_id=None, session=None):
        """Call a function (its source) with `arg` in the main world of the main frame (or `frame_id`/`world`).
        Raises PageError when it throws (the thrown message only in its detail)."""
        params = {"expression": call_expression(fn_source, arg), "awaitPromise": True, "returnByValue": True}
        s = session or self.session
        if world != "main" or frame_id:
            s2, cid = self._context_id(frame_id or self.main_frame.id, world)
            if cid is None:
                raise RuntimeError("page.evaluate: Frame does not yet have the execution context")
            s, params["contextId"] = s2, cid
        r = self.conn.call("Runtime.evaluate", params, s, timeout)
        if r.get("exceptionDetails"):
            d = r["exceptionDetails"]
            text = ((d.get("exception") or {}).get("description") or d.get("text") or "error").splitlines()[0]
            raise PageError(text)
        return from_tree((r.get("result") or {}).get("value"))

    def evaluate_in_all_frames(self, fn_source, arg=None, world="utility"):
        """Like Playwright's safeNonStallingEvaluateInAllFrames: every frame's context of `world`, errors ignored."""
        for (s, cid), (fid, w) in list(self.contexts.items()):
            if w != world or fid not in self.frames:
                continue
            with contextlib.suppress(CDPError):
                self.conn.call("Runtime.evaluate", {"expression": call_expression(fn_source, arg),
                                                    "awaitPromise": True, "returnByValue": True, "contextId": cid}, s, 30)

    def add_style_tag(self, content):
        """page.addStyleTag({content}): a <style> appended to <head>, resolved when the sheet loads.

        Playwright hands the <style> back as an element handle and describes it with its injected script, created in
        the page's main world on first use. That script's constructor registers capture listeners for pointer and
        touch events on the window (passive: false). Non-passive touch listeners change how Chrome rasterizes the page
        afterwards (measured: anti-aliased edges of images differ), so the same listeners are registered here at the
        same moment: the first style tag of each document."""
        self.evaluate(_ADD_STYLE, content)
        self._injected_listeners("main")

    def _injected_listeners(self, world):
        doc = self.main_frame.document if self.main_frame else None
        done = self.__dict__.setdefault("_listeners_done", set())
        if doc and (doc, world) not in done:
            done.add((doc, world))
            with contextlib.suppress(RuntimeError, CDPError):
                self.evaluate(_HIT_TARGET_LISTENERS, None, world=world)

    def emulate_media(self, color_scheme):
        self.media["color_scheme"] = color_scheme
        for s, kind in list(self.sessions.items()):
            if kind != "worker":
                self.conn.try_call("Emulation.setEmulatedMedia", self._media_params(), s)

    # -- screenshots (Playwright screenshotter + crPage.takeScreenshot)
    def _prepare(self, disable_animations):
        self.evaluate_in_all_frames(_PREPARE, [None, True, bool(disable_animations), False])
        with contextlib.suppress(RuntimeError, CDPError):
            self.evaluate("() => document.fonts.ready.then(() => undefined)", None, world="utility")

    def _restore(self):
        self.evaluate_in_all_frames("() => window.__pwCleanupScreenshot && window.__pwCleanupScreenshot()")

    def _capture(self, clip, beyond):
        """Page.captureScreenshot of `clip`. 'Unable to capture screenshot' is tried once more (a note on stderr); a
        second one is a CDPError naming the target's state. A capture whose page crashed meanwhile is TargetCrashed
        (Connection.crash_after), not tried again here: the site command's crash retry takes it."""
        params = {"format": "png", "clip": clip, "captureBeyondViewport": beyond}
        try:
            r = self.conn.call("Page.captureScreenshot", params, self.session, 120)
        except TargetCrashed:
            raise
        except CDPError as exc:
            if UNABLE_TO_CAPTURE not in str(exc):
                raise
            print("note: the browser could not capture a screenshot; retried once", file=sys.stderr)
            try:
                r = self.conn.call("Page.captureScreenshot", params, self.session, 120)
            except TargetCrashed:
                raise
            except CDPError as again:
                if UNABLE_TO_CAPTURE not in str(again):
                    raise
                raise CDPError(f"{again} (twice); {self._target_state(params)}") from None
        return base64.b64decode(r["data"])

    def _target_state(self, params):
        """One line on the page target when a capture failed twice: its URL and attachment, the document's visibility
        and focus, its content size and the clip asked for (each part best effort)."""
        info = (self.conn.try_call("Target.getTargetInfo", {"targetId": self.target_id}, timeout=5) or {}).get(
            "targetInfo") or {}
        doc = self.conn.try_call("Runtime.evaluate", {
            "expression": "({v: document.visibilityState, f: document.hasFocus()})", "returnByValue": True},
            self.session, 5) or {}
        doc = (doc.get("result") or {}).get("value") or {}
        size = (self.conn.try_call("Page.getLayoutMetrics", session=self.session, timeout=5) or {}).get(
            "cssContentSize") or {}
        return (f"target: {info.get('type', '?')} {info.get('url', '?')}, attached {info.get('attached', '?')}, "
                f"visibility {doc.get('v', '?')}, focus {doc.get('f', '?')}, "
                f"content {size.get('width', '?')}x{size.get('height', '?')}, clip {params['clip']}, "
                f"captureBeyondViewport {params['captureBeyondViewport']}")

    def screenshot(self, path, full_page=False, clip=None, animations="disabled"):
        """page.screenshot({path, fullPage, clip, animations, caret: 'hide'})."""
        vw, vh = self.opts["viewport"]
        self._prepare(animations == "disabled")
        try:
            if full_page:
                size = self.evaluate(_FULL_PAGE_SIZE, None, world="utility")
                doc = {"x": 0, "y": 0, "width": size["width"], "height": size["height"]}
                fits = size["width"] <= vw and size["height"] <= vh
                if clip:
                    doc = _trim_clip(clip, doc)
                data = self._capture(dict(doc, scale=1), not fits)
            else:
                rect = _trim_clip(clip, {"width": vw, "height": vh}) if clip else {"x": 0, "y": 0, "width": vw, "height": vh}
                m = self.conn.call("Page.getLayoutMetrics", session=self.session)
                vv = m["visualViewport"]
                doc = {"x": vv["pageX"] + rect["x"], "y": vv["pageY"] + rect["y"],
                       "width": math.floor(rect["width"] / vv["scale"] + 1e-3),
                       "height": math.floor(rect["height"] / vv["scale"] + 1e-3)}
                data = self._capture(dict(doc, scale=vv["scale"]), False)
        finally:
            self._restore()
        _write(path, data)
        return data

    def screenshot_element(self, selector, path, animations="allow", timeout=30):
        """locator(selector).first().screenshot({path}): visible and stable, scrolled into view, its border box."""
        vw, vh = self.opts["viewport"]
        self._prepare(animations == "disabled")
        self._injected_listeners("utility")  # the locator's injected script, created in the utility world
        try:
            deadline = time.monotonic() + timeout
            while True:
                state = self.evaluate(_ELEMENT_STATE, selector)
                if state == "ok":
                    break
                if time.monotonic() > deadline:
                    raise RuntimeError(f"locator.screenshot: Timeout {timeout * 1000}ms exceeded.")
                self.conn.sleep(0.1)
            obj = self.conn.call("Runtime.evaluate", {"expression": f"document.querySelector({json.dumps(selector)})"},
                                 self.session)["result"].get("objectId")
            self.conn.try_call("DOM.scrollIntoViewIfNeeded", {"objectId": obj}, self.session)
            quad = self.conn.call("DOM.getBoxModel", {"objectId": obj}, self.session)["model"]["border"]
            x, y = min(quad[0::2]), min(quad[1::2])
            w, h = max(quad[0::2]) - x, max(quad[1::2]) - y
            if not (w and h):
                raise RuntimeError("locator.screenshot: Node has 0 width or height.")
            scroll = self.evaluate("() => ({x: window.scrollX, y: window.scrollY})", None, world="utility")
            ex, ey = math.floor(x + scroll["x"] + 1e-3), math.floor(y + scroll["y"] + 1e-3)
            ex2, ey2 = math.ceil(x + scroll["x"] + w - 1e-3), math.ceil(y + scroll["y"] + h - 1e-3)
            data = self._capture({"x": ex, "y": ey, "width": ex2 - ex, "height": ey2 - ey, "scale": 1},
                                 not (w <= vw and h <= vh))
        finally:
            self._restore()
        _write(path, data)
        return data

    def capture_clip(self, path, clip):
        """A raw Page.captureScreenshot of a document rect (scale in clip), beyond the viewport."""
        data = self._capture(clip, True)
        _write(path, data)
        return data

    def close(self):
        if self.closed:
            return
        self.closed = True
        for s in list(self.sessions):
            self.conn.off_session(s)
            self.conn.crashed.discard(s)
        if self.context:
            self.conn.try_call("Target.disposeBrowserContext", {"browserContextId": self.context}, timeout=30)
        elif self.target_id:
            self.conn.try_call("Target.closeTarget", {"targetId": self.target_id}, timeout=30)
        for f in list(self.frames.values()):
            f.stop_idle_timer()


def _trim_clip(clip, size):
    x1 = max(0, min(clip["x"], size["width"]))
    y1 = max(0, min(clip["y"], size["height"]))
    x2 = max(0, min(clip["x"] + clip["width"], size["width"]))
    y2 = max(0, min(clip["y"] + clip["height"], size["height"]))
    if x2 - x1 <= 0 or y2 - y1 <= 0:
        raise RuntimeError("Clipped area is either empty or outside the resulting image")
    return {"x": x1, "y": y1, "width": x2 - x1, "height": y2 - y1}


def _write(path, data):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)


_ADD_STYLE = r"""async (content) => {
  const style = document.createElement('style');
  style.type = 'text/css';
  style.appendChild(document.createTextNode(content));
  const promise = new Promise((res, rej) => { style.onload = res; style.onerror = rej; });
  document.head.appendChild(style);
  await promise;
}"""

# The window listeners Playwright's injected script registers when it is created (InjectedScript
# _setupHitTargetInterceptors and _setupGlobalListenersRemovalDetection): no-op capture listeners for the hit-target
# events, re-registered if the document element is replaced. Compiling that script takes Playwright a few frames, so
# its listeners arrive after the style change has been drawn; waiting two animation frames reproduces that order (with
# the listeners registered at once, 3 of 10 runs rasterized images differently from the Node tool; after the frames,
# none did).
_HIT_TARGET_LISTENERS = r"""async () => {
  await Promise.race([new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))),
                      new Promise(r => setTimeout(r, 100))]);
  const events = ['mousemove', 'pointerdown', 'pointerup', 'touchstart', 'touchend', 'touchcancel', 'mousedown',
    'mouseup', 'click', 'auxclick', 'dblclick', 'contextmenu'];
  const listener = () => undefined;
  const add = () => { for (const e of events) window.addEventListener(e, listener, { capture: true, passive: false }); };
  const check = '__playwright_global_listeners_check__';
  let seen = false;
  const mark = () => { seen = true; };
  window.addEventListener(check, mark);
  new MutationObserver((entries) => {
    if (!entries.some(e => Array.from(e.addedNodes).includes(document.documentElement))) return;
    seen = false;
    window.dispatchEvent(new CustomEvent(check));
    if (seen) return;
    window.addEventListener(check, mark);
    add();
  }).observe(document, { childList: true });
  add();
}"""

_FULL_PAGE_SIZE = r"""() => {
  if (!document.body || !document.documentElement) return null;
  return {
    width: Math.max(document.body.scrollWidth, document.documentElement.scrollWidth, document.body.offsetWidth,
      document.documentElement.offsetWidth, document.body.clientWidth, document.documentElement.clientWidth),
    height: Math.max(document.body.scrollHeight, document.documentElement.scrollHeight, document.body.offsetHeight,
      document.documentElement.offsetHeight, document.body.clientHeight, document.documentElement.clientHeight),
  };
}"""

# Before a screenshot, in every frame (Playwright's screenshotter): finite animations jump to their end, infinite
# ones are cancelled (and resumed afterwards), carets in inputs are hidden; window.__pwCleanupScreenshot undoes it.
# Adapted from Playwright's inPagePrepareForScreenshots, Apache-2.0; see THIRD_PARTY_NOTICES.md.
_PREPARE = r"""([screenshotStyle, hideCaret, disableAnimations, syncAnimations]) => {
  if (syncAnimations) {
    const style = document.createElement('style');
    style.textContent = 'body {}';
    document.head.appendChild(style);
    document.documentElement.getBoundingClientRect();
    style.remove();
  }
  if (!screenshotStyle && !hideCaret && !disableAnimations) return;
  const collectRoots = (root, roots = []) => {
    roots.push(root);
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT);
    do {
      const node = walker.currentNode;
      const shadowRoot = node instanceof Element ? node.shadowRoot : null;
      if (shadowRoot) collectRoots(shadowRoot, roots);
    } while (walker.nextNode());
    return roots;
  };
  const roots = collectRoots(document);
  const cleanups = [];
  if (screenshotStyle) {
    for (const root of roots) {
      const tag = document.createElement('style');
      tag.textContent = screenshotStyle;
      if (root === document) document.documentElement.append(tag); else root.append(tag);
      cleanups.push(() => tag.remove());
    }
  }
  if (hideCaret) {
    const saved = new Map();
    for (const root of roots) {
      root.querySelectorAll('input,textarea,[contenteditable]').forEach(el => {
        saved.set(el, { value: el.style.getPropertyValue('caret-color'), priority: el.style.getPropertyPriority('caret-color') });
        el.style.setProperty('caret-color', 'transparent', 'important');
      });
    }
    cleanups.push(() => { for (const [el, v] of saved) el.style.setProperty('caret-color', v.value, v.priority); });
  }
  if (disableAnimations) {
    const resume = new Set();
    const handle = (root) => {
      for (const a of root.getAnimations()) {
        if (!a.effect || a.playbackRate === 0 || resume.has(a)) continue;
        const end = a.effect.getComputedTiming().endTime;
        if (Number.isFinite(end)) { try { a.finish(); } catch (e) {} }
        else { try { a.cancel(); resume.add(a); } catch (e) {} }
      }
    };
    for (const root of roots) {
      const h = handle.bind(null, root);
      h();
      root.addEventListener('transitionrun', h);
      root.addEventListener('animationstart', h);
      cleanups.push(() => { root.removeEventListener('transitionrun', h); root.removeEventListener('animationstart', h); });
    }
    cleanups.push(() => { for (const a of resume) { try { a.play(); } catch (e) {} } });
  }
  window.__pwCleanupScreenshot = () => { for (const c of cleanups) c(); delete window.__pwCleanupScreenshot; };
}"""

# Playwright's element states for a screenshot: visible (visibility: visible and a non-empty box, display:contents
# through its children) and stable (the same box in two animation frames).
_ELEMENT_STATE = r"""async (selector) => {
  const el = document.querySelector(selector);
  if (!el) return 'missing';
  const visible = (e) => {
    const s = getComputedStyle(e);
    if (s.display === 'contents') {
      for (let c = e.firstChild; c; c = c.nextSibling) {
        if (c.nodeType === 1 && visible(c)) return true;
        if (c.nodeType === 3) { const r = document.createRange(); r.selectNode(c); const b = r.getBoundingClientRect(); if (b.width > 0 && b.height > 0) return true; }
      }
      return false;
    }
    if (typeof e.checkVisibility === 'function' && !e.checkVisibility()) return false;
    if (s.visibility !== 'visible') return false;
    const r = e.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };
  if (!visible(el)) return 'hidden';
  const box = () => { const r = el.getBoundingClientRect(); return [r.x, r.y, r.width, r.height].join(); };
  const a = await new Promise(r => requestAnimationFrame(() => r(box())));
  const b = await new Promise(r => requestAnimationFrame(() => r(box())));
  return a === b ? 'ok' : 'moving';
}"""
