"""`brand.py build --json` render lists over a cold, a no-op and a one-set (`--sets B`) build; per-set failure
isolation (one broken set, a broken browser); one browser per build process (browserlib.LAUNCHES), and two builds at
once in separate processes.

Needs a Chromium-based browser for the card render; skipped when none is installed.
"""
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "skills", "brand-identity", "scripts")
sys.path.insert(0, SCRIPTS)
sys.path.append(os.path.join(ROOT, "tools"))
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

import bench_build  # noqa: E402
import identity_board  # noqa: E402
import identity_card  # noqa: E402
import render_png  # noqa: E402

HAS_BROWSER = bool(render_png.find_browser())
BRAND = os.path.join(SCRIPTS, "brand.py")


def run_brand(*args, env=None, cwd=None):
    return subprocess.run([sys.executable, BRAND, *args], cwd=cwd, env=env, capture_output=True, text=True)


def snapshot(root):
    """Relative path -> (st_mtime_ns, st_size) for every file under root."""
    return bench_build.snapshot(root, [""])


def make_work(tmp, n):
    """`brand.py init` in tmp with an isolated font cache and n offline sets; returns (work, env, draft)."""
    cache = os.path.join(tmp, "xdg-cache")
    os.makedirs(cache)
    env = {**os.environ, "XDG_CACHE_HOME": cache}
    r = run_brand("init", "Ferrow", "--sets", str(n), "--langs", "en", "--numbers", env=env, cwd=tmp)
    if r.returncode != 0:
        raise RuntimeError(f"init failed: {r.stderr}")
    work = os.path.join(tmp, "brand-identity", "ferrow")
    draft = bench_build.offline_draft(n)
    write_draft(work, draft)
    return work, env, draft


def write_draft(work, draft):
    with open(os.path.join(work, "sets.json"), "w", encoding="utf-8") as fh:
        json.dump(draft, fh)


def identity(work, sid):
    with open(os.path.join(work, "sets", sid, "identity.json"), encoding="utf-8") as fh:
        return json.load(fh)


def build_info(build):
    """The build-level `_build` entry (rendered, skipped, board) of one `build --json` stdout."""
    return json.loads(build.stdout)["_build"]


def card_renders(build):
    """{card path: times drawn} from one `build --json` stdout."""
    return Counter(p for p in build_info(build)["rendered"] if p.endswith("card.png"))


def site_srcs(html):
    """The src of every image inside the board's `class="site"` blocks."""
    out = []
    for block in re.split(r'class="col', html)[1:]:
        if 'class="site"' in block:
            out += re.findall(r'src="([^"]+)"', block.split('class="site"', 1)[1])
    return out


def board_html(work):
    with open(os.path.join(work, "board.html"), encoding="utf-8") as fh:
        return fh.read()


def site_apply(work):
    with open(os.path.join(work, "site", "apply.json"), encoding="utf-8") as fh:
        return json.load(fh)


def only(snap, prefixes):
    return {k: v for k, v in snap.items() if k.startswith(prefixes)}


@unittest.skipUnless(HAS_BROWSER, "no Chromium-based browser")
class Incremental(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.work, cls.env, draft = make_work(cls.tmp, 3)
        cls.cold = run_brand("build", cls.work, "--json", env=cls.env)
        cls.snap_cold = snapshot(cls.work)
        cls.noop = run_brand("build", cls.work, "--json", env=cls.env)
        cls.snap_noop = snapshot(cls.work)
        draft["sets"][1]["identity"]["set"]["name"] += " II"
        write_draft(cls.work, draft)
        cls.sets_b = run_brand("build", cls.work, "--sets", "B", "--json", env=cls.env)
        cls.snap_sets_b = snapshot(cls.work)
        cls.sets_b_forced = run_brand("build", cls.work, "--sets", "B", "--force", "--json", env=cls.env)
        cls.snap_sets_b_forced = snapshot(cls.work)
        cls.forced = run_brand("build", cls.work, "--force", "--json", env=cls.env)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_every_build_exits_cleanly(self):
        for name in ("cold", "noop", "sets_b", "sets_b_forced", "forced"):
            r = getattr(self, name)
            self.assertEqual(r.returncode, 0, f"{name}: {r.stderr}")

    def test_json_keeps_set_keys_and_puts_build_fields_under_build(self):
        data = json.loads(self.cold.stdout)
        self.assertEqual(set(data), {"A", "B", "C", "_build"})
        for sid in "ABC":
            self.assertLessEqual({"findings", "defaults"}, set(data[sid]))
        info = data["_build"]
        self.assertEqual(set(info), {"rendered", "skipped", "board"})
        self.assertIsInstance(info["rendered"], list)
        self.assertIsInstance(info["skipped"], list)
        self.assertIn("sets/A/card.png", info["rendered"])
        self.assertIn("board.png", info["rendered"])
        self.assertIn("review.png", info["rendered"])

    def test_cold_build_renders_each_card_once(self):
        self.assertEqual(card_renders(self.cold),
                         {"sets/A/card.png": 1, "sets/B/card.png": 1, "sets/C/card.png": 1})

    def test_identity_records_the_card_hash(self):
        with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": self.env["XDG_CACHE_HOME"]}):
            for sid in "ABC":
                set_dir = os.path.join(self.work, "sets", sid)
                self.assertEqual(identity(self.work, sid)["derived"][0]["inputs_sha256"],
                                 identity_card.inputs_sha(set_dir), sid)

    def test_cold_and_warm_font_cache_audit_alike(self):
        """The cold build starts with an empty font cache, the no-op build with a warm one."""
        cold, noop = json.loads(self.cold.stdout), json.loads(self.noop.stdout)
        for sid in "ABC":
            self.assertEqual(noop[sid]["findings"], cold[sid]["findings"], sid)

    def test_noop_build_renders_nothing(self):
        noop = build_info(self.noop)
        self.assertEqual(noop["rendered"], [])
        self.assertLessEqual({"sets/A/card.png", "sets/B/card.png", "sets/C/card.png", "board.png", "review.png"},
                             set(noop["skipped"]))
        idents = tuple(f"sets/{sid}/identity.json" for sid in "ABC")
        self.assertEqual(only(self.snap_noop, idents), only(self.snap_cold, idents))

    def test_noop_build_writes_no_file(self):
        """Only the board record's modification time moves (touched so `brand.py next` sees the build as done);
        its size, like every other file's mtime and size, stays."""
        record = ".cache/board.json"
        noop, cold = dict(self.snap_noop), dict(self.snap_cold)
        self.assertGreater(noop[record][0], cold[record][0])
        self.assertEqual(noop.pop(record)[1], cold.pop(record)[1])
        self.assertEqual(noop, cold)

    def test_noop_build_skips_set_builds(self):
        cold, noop = json.loads(self.cold.stdout), json.loads(self.noop.stdout)
        for sid in "ABC":
            self.assertIs(cold[sid]["built"], True, sid)
            self.assertIs(noop[sid]["built"], False, sid)

    def test_force_rebuilds_and_redraws_everything(self):
        forced = build_info(self.forced)
        self.assertEqual(card_renders(self.forced),
                         {"sets/A/card.png": 1, "sets/B/card.png": 1, "sets/C/card.png": 1})
        self.assertIn("board.png", forced["rendered"])
        self.assertIn("review.png", forced["rendered"])
        self.assertEqual(forced["skipped"], [])
        for sid in "ABC":
            self.assertIs(json.loads(self.forced.stdout)[sid]["built"], True, sid)

    def test_sets_b_leaves_other_sets_untouched(self):
        others = ("sets/A/", "sets/C/", "kit/")
        self.assertEqual(only(self.snap_noop, others), only(self.snap_sets_b, others))
        self.assertEqual(Counter(build_info(self.sets_b)["rendered"]),
                         {"sets/B/card.png": 1, "board.png": 1, "review.png": 1})

    def test_sets_b_force_leaves_other_sets_untouched(self):
        others = ("sets/A/", "sets/C/", "kit/")
        self.assertEqual(only(self.snap_sets_b, others), only(self.snap_sets_b_forced, others))
        self.assertEqual(Counter(build_info(self.sets_b_forced)["rendered"]),
                         {"sets/B/card.png": 1, "board.png": 1, "review.png": 1})


@unittest.skipUnless(HAS_BROWSER, "no Chromium-based browser")
class SiteMock(unittest.TestCase):
    """A build with `brief.site` applies the site, then draws the board once."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.work, cls.env, _draft = make_work(cls.tmp, 3)
        path = os.path.join(cls.work, "brief.json")
        with open(path, encoding="utf-8") as fh:
            brief = json.load(fh)
        brief["site"] = "mock:landing"
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(brief, fh, indent=2)
        cls.r = run_brand("build", cls.work, "--json", env=cls.env)
        cls.build_board = board_html(cls.work)
        cls.apply = run_brand("site", "apply", "mock", cls.work, env=cls.env)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_site_build_draws_the_board_once(self):
        self.assertEqual(self.r.returncode, 0, self.r.stdout + self.r.stderr)
        rendered = Counter(build_info(self.r)["rendered"])
        self.assertEqual(rendered["board.png"], 1, rendered)
        self.assertEqual(rendered["review.png"], 1, rendered)

    def test_build_json_board_has_its_paths(self):
        board = build_info(self.r)["board"]
        self.assertEqual(board["abs"], os.path.join(self.work, "board.png"))
        self.assertEqual(board["path"], board["abs"])  # the work folder is not under the test's cwd
        self.assertIs(board["temporary"], True)
        self.assertIn("findings", board)

    def test_site_apply_prints_the_board_path(self):
        self.assertEqual(self.apply.returncode, 0, self.apply.stdout + self.apply.stderr)
        self.assertIn(f"board: {os.path.join(self.work, 'board.png')}", self.apply.stdout)

    def assert_each_set_shows_its_site(self, html):
        self.assertEqual(html.count('class="site"'), 3)
        srcs = site_srcs(html)
        for sid, st in site_apply(self.work)["sets"].items():
            prefix = st["dir"].replace(os.sep, "/") + "/"
            self.assertTrue(any(s.startswith(prefix) for s in srcs), (sid, prefix, srcs))
        for s in srcs:
            self.assertTrue(os.path.isfile(os.path.join(self.work, s)), s)

    def test_board_shows_each_sets_applied_site(self):
        self.assertEqual(self.apply.returncode, 0, self.apply.stdout + self.apply.stderr)
        self.assert_each_set_shows_its_site(board_html(self.work))

    def test_site_build_board_shows_shots(self):
        self.assert_each_set_shows_its_site(self.build_board)  # the build draws the board after the site apply

    def test_missing_shot_is_not_referenced(self):
        self.assertEqual(self.apply.returncode, 0, self.apply.stdout + self.apply.stderr)
        tmp = tempfile.mkdtemp()  # a copy: the shared work folder stays as the other tests expect it
        self.addCleanup(shutil.rmtree, tmp, True)
        work = os.path.join(tmp, "ferrow")
        shutil.copytree(self.work, work)
        sets = site_apply(work)["sets"]
        os.remove(os.path.join(work, sets["A"]["shots"]["landing-desktop"]))
        r = run_brand("site", "apply", "mock", work, "--sets", "B", env=self.env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        srcs = site_srcs(board_html(work))
        prefix = {sid: st["dir"].replace(os.sep, "/") + "/" for sid, st in sets.items()}
        self.assertFalse([s for s in srcs if s.startswith(prefix["A"])], srcs)
        for sid in "BC":
            self.assertTrue(any(s.startswith(prefix[sid]) for s in srcs), (sid, srcs))
        for s in srcs:
            self.assertTrue(os.path.isfile(os.path.join(work, s)), s)


@unittest.skipUnless(HAS_BROWSER, "no Chromium-based browser")
class BoardCache(unittest.TestCase):
    def test_board_render_that_raises_leaves_the_board_stale(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        work, env, _draft = make_work(tmp, 2)
        cold = run_brand("build", work, "--json", env=env)
        self.assertEqual(cold.returncode, 0, cold.stdout + cold.stderr)
        shot = os.path.join(work, "site", "a", "landing-desktop.png")  # a site shot the board shows
        os.makedirs(os.path.dirname(shot))
        shutil.copy(os.path.join(work, "sets", "A", "card.png"), shot)
        with open(os.path.join(work, "site", "apply.json"), "w", encoding="utf-8") as fh:
            json.dump({"schema": "brand-identity/site-apply@1", "source": "mock",
                       "sets": {"A": {"dir": "site/a", "shots": {"landing-desktop": "site/a/landing-desktop.png"}}}},
                      fh)
        real = identity_board._render_pages

        def review_fails(jobs):  # the board and the review come in one call: only the review's job fails
            drawn = iter(real([j for j in jobs if not j["png"].endswith("review.png")]))
            return [RuntimeError("review render failed") if j["png"].endswith("review.png") else next(drawn)
                    for j in jobs]

        with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": env["XDG_CACHE_HOME"]}):
            with mock.patch.object(identity_board, "_render_pages", review_fails):
                with self.assertRaises(RuntimeError):
                    identity_board.render(work)  # board.png now shows the shot; review.png does not
            os.remove(shot)  # back to the inputs of the last finished board
            again = identity_board.render(work)
        self.assertIn("board.png", again["rendered"])
        self.assertIn("review.png", again["rendered"])


@unittest.skipUnless(HAS_BROWSER, "no Chromium-based browser")
class BoardRecord(unittest.TestCase):
    """What `.cache/board.json` and the drawn files must hold for `identity_board.render` to skip the board."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.work, cls.env, _draft = make_work(cls.tmp, 2)
        cold = run_brand("build", cls.work, "--json", env=cls.env)
        if cold.returncode != 0:
            raise RuntimeError(cold.stdout + cold.stderr)
        cls.record = os.path.join(cls.work, ".cache", "board.json")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def render(self):
        with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": self.env["XDG_CACHE_HOME"]}):
            return identity_board.render(self.work)

    def assert_redrawn(self, r):
        self.assertIn("board.png", r["rendered"])
        self.assertIn("review.png", r["rendered"])

    def test_unchanged_board_is_skipped(self):
        self.render()
        self.assertIn("board.png", self.render()["skipped"])

    def test_malformed_record_redraws(self):
        for bad in ({"board_findings": "x"}, {"review_size": 5}, {"review_size": [1, "2"]},
                    {"review_size": [1, 2, 3]}, {"board_findings": None}):
            with self.subTest(bad=bad):
                self.render()  # a valid record first
                with open(self.record, encoding="utf-8") as fh:
                    rec = json.load(fh)
                with open(self.record, "w", encoding="utf-8") as fh:
                    json.dump({**rec, **bad}, fh)  # the hash still matches
                self.assert_redrawn(self.render())

    def test_malformed_record_build_exits_cleanly(self):
        self.render()  # a valid record first
        with open(self.record, encoding="utf-8") as fh:
            rec = json.load(fh)
        with open(self.record, "w", encoding="utf-8") as fh:
            json.dump({**rec, "review_size": 5}, fh)  # the hash still matches: only the shape check stops a crash
        r = run_brand("build", self.work, "--json", env=self.env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("board.png", build_info(r)["rendered"])

    def test_missing_table_or_review_redraws(self):
        for name in ("table.md", "review.png"):
            with self.subTest(name=name):
                self.render()
                os.remove(os.path.join(self.work, name))
                self.assert_redrawn(self.render())
                self.assertTrue(os.path.isfile(os.path.join(self.work, name)))


@unittest.skipUnless(HAS_BROWSER, "no Chromium-based browser")
class Legacy(unittest.TestCase):
    def test_old_derived_hash_renders_once(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        work, env, _draft = make_work(tmp, 3)
        cold = run_brand("build", work, "--json", env=env)
        self.assertEqual(cold.returncode, 0, cold.stdout + cold.stderr)
        for sid in "ABC":  # a v1.1 work folder: derived hashes the old way, the card cache is a bare list
            path = os.path.join(work, "sets", sid, "identity.json")
            ident = identity(work, sid)
            ident["derived"][0]["inputs_sha256"] = "0" * 64
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(ident, fh, indent=2)
            cache = os.path.join(work, ".cache", "cards", f"{sid}.json")
            with open(cache, encoding="utf-8") as fh:
                findings = json.load(fh)["findings"]
            with open(cache, "w", encoding="utf-8") as fh:
                json.dump(findings, fh)
        again = run_brand("build", work, "--json", env=env)
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertEqual(card_renders(again), {"sets/A/card.png": 1, "sets/B/card.png": 1, "sets/C/card.png": 1})
        third = run_brand("build", work, "--json", env=env)
        self.assertEqual(card_renders(third), {})


@unittest.skipUnless(HAS_BROWSER, "no Chromium-based browser")
class Isolation(unittest.TestCase):
    """Set B's display face has no family (the type step raises); C's axes are off the -2..+2 scale (its
    identity.json cannot be read back, so its card cannot render)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.work, env, draft = make_work(cls.tmp, 3)
        del draft["sets"][1]["identity"]["type"]["display"]["family"]
        draft["sets"][2]["identity"]["axes"] = {"warm_cool": 9, "quiet_loud": 1}
        write_draft(cls.work, draft)
        cls.r = run_brand("build", cls.work, env=env)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def line(self, sid):
        return next(x for x in self.r.stdout.splitlines() if x.startswith(sid))

    def test_one_broken_set_does_not_stop_the_others(self):
        self.assertEqual(self.r.returncode, 1, self.r.stdout + self.r.stderr)
        self.assertNotIn("Traceback", self.r.stderr)
        self.assertTrue(os.path.isfile(os.path.join(self.work, "sets", "A", "card.png")))
        self.assertTrue(identity(self.work, "A")["audit"]["passed"])
        self.assertIn("✔", self.line("A"))
        self.assertIn("✘", self.line("B"))
        self.assertIn("✘", self.line("C"))
        self.assertTrue(os.path.isfile(os.path.join(self.work, "board.png")))
        self.assertIn("board.set-unreadable", self.r.stdout)  # C's identity.json cannot be read back

    def test_gate_counts_match_findings(self):
        for sid in "ABC":
            audit = identity(self.work, sid)["audit"]
            gates = sum(f["severity"] == "gate" for f in audit["findings"])
            self.assertEqual(audit["counts"]["gate"], gates, sid)
            self.assertEqual(audit["passed"], audit["counts"]["gate"] == 0, sid)

    def test_broken_set_gate_names_the_component(self):
        ids_b = {f["id"] for f in identity(self.work, "B")["audit"]["findings"]}
        self.assertTrue(ids_b & {"type.error", "type.display.resolve"}, ids_b)
        ids_c = {f["id"] for f in identity(self.work, "C")["audit"]["findings"]}
        self.assertIn("card.render-error", ids_b | ids_c)


@unittest.skipUnless(HAS_BROWSER, "no Chromium-based browser")
class LongPath(unittest.TestCase):
    """Isolation's three sets built in a work folder under a long path with spaces and Turkish letters: the board,
    review, table and temp-folder lines carry that path and fill the stdout cap, which must still keep every set's
    result line. ~90 characters, so the deepest kit file stays under Windows' 260 even from CI's temp folder."""

    LONG = "a long folder for the brand work with spaces Çalışma Klasörü ve uzun bir klasör adı şğüöçı"

    @classmethod
    def setUpClass(cls):
        cls.tmp = os.path.join(tempfile.mkdtemp(), cls.LONG)
        os.makedirs(cls.tmp)
        cls.work, env, draft = make_work(cls.tmp, 3)
        del draft["sets"][1]["identity"]["type"]["display"]["family"]
        draft["sets"][2]["identity"]["axes"] = {"warm_cool": 9, "quiet_loud": 1}
        write_draft(cls.work, draft)
        cls.r = run_brand("build", cls.work, env=env)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(os.path.dirname(cls.tmp), ignore_errors=True)

    def test_capped_summary_keeps_every_set_line_and_the_board_lines(self):
        out = self.r.stdout
        self.assertEqual(self.r.returncode, 1, out + self.r.stderr)
        self.assertIn("... details: sets/X/identity.json audit (--full)", out)  # the cap was hit
        lines = out.splitlines()
        for sid, mark in (("A", "✔"), ("B", "✘"), ("C", "✘")):
            line = next((x for x in lines if x.startswith(sid)), None)
            self.assertIsNotNone(line, f"set {sid} line cut from:\n{out}")
            self.assertIn(mark, line)
        for prefix in ("review: ", "board: ", "warn work.temporary: ", "warn board.set-unreadable: "):
            self.assertTrue(any(x.startswith(prefix) for x in lines), f"{prefix!r} missing from:\n{out}")
        self.assertIn("  GATE ", out)  # detail lines are cut to fit, not all dropped


@unittest.skipUnless(HAS_BROWSER, "no Chromium-based browser")
class Exit(unittest.TestCase):
    """`build --json` exits 1 on a gate or a failed board, like the text summary."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.work, cls.env, draft = make_work(cls.tmp, 1)
        draft["sets"][0]["symbol_svg"] = '<svg viewBox="0 0 100 100"><text x="10" y="50">F</text></svg>'
        write_draft(cls.work, draft)
        cls.first = run_brand("build", cls.work, "--json", env=cls.env)
        cls.second = run_brand("build", cls.work, "--json", env=cls.env)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_json_exit_code_is_nonzero_on_a_gate(self):
        self.assertEqual(self.first.returncode, 1, self.first.stdout + self.first.stderr)
        findings = json.loads(self.first.stdout)["A"]["findings"]
        self.assertTrue([f for f in findings if f["severity"] == "gate"], findings)
        self.assertEqual(self.second.returncode, 1, self.second.stdout + self.second.stderr)

    def test_gated_set_is_rebuilt_next_time(self):
        self.assertIs(json.loads(self.second.stdout)["A"]["built"], True)

    def test_json_board_findings_on_success(self):
        board = build_info(self.first)["board"]
        self.assertEqual(board["findings"], [])
        self.assertEqual(sorted(board), ["abs", "findings", "path", "temporary"])

    def test_json_reports_no_readable_set(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        work, env, draft = make_work(tmp, 1)
        draft["sets"][0]["identity"]["axes"] = {"warm_cool": 9, "quiet_loud": 1}
        write_draft(work, draft)
        r = run_brand("build", work, "--json", env=env)
        self.assertNotIn("Traceback", r.stderr)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("no readable set", build_info(r)["board"]["error"])


@unittest.skipUnless(HAS_BROWSER, "no Chromium-based browser")
class DraftErrorsAfterACachedBuild(unittest.TestCase):
    """An error that comes from another entry or the top level of sets.json is not in a set's inputs hash; a set
    whose record carries one is built and gated, not taken from its build record."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.work, self.env, self.draft = make_work(self.tmp, 2)
        first = run_brand("build", self.work, env=self.env)
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)

    def test_a_duplicate_set_id_gates_after_a_build(self):
        copy_a = json.loads(json.dumps(self.draft["sets"][0]))
        copy_a["identity"]["set"]["name"] += " II"
        self.assertEqual(copy_a["identity"]["set"]["id"], "A")
        self.draft["sets"].append(copy_a)
        write_draft(self.work, self.draft)
        r = run_brand("build", self.work, env=self.env)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("is used by sets[0] too", r.stdout)

    def test_a_wrong_sets_schema_gates_after_a_build(self):
        self.draft["schema"] = "brand-identity/sets@0"
        write_draft(self.work, self.draft)
        r = run_brand("build", self.work, env=self.env)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("sets: schema: must be 'brand-identity/sets@1'", r.stdout)


@unittest.skipUnless(HAS_BROWSER, "no Chromium-based browser")
class MalformedRecord(unittest.TestCase):
    def test_malformed_build_record_counts_as_stale(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        work, env, _draft = make_work(tmp, 1)
        r = run_brand("build", work, "--json", env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        rec = os.path.join(work, ".cache", "build", "A.json")
        with open(rec, encoding="utf-8") as fh:
            current = json.load(fh)["inputs_sha256"]
        for bad in ("[]", json.dumps({"inputs_sha256": current, "findings": "x"})):
            with open(rec, "w", encoding="utf-8") as fh:
                fh.write(bad)
            r = run_brand("build", work, "--json", env=env)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertNotIn("Traceback", r.stderr)
            self.assertIs(json.loads(r.stdout)["A"]["built"], True, bad)


@unittest.skipIf(os.name == "nt" or not shutil.which("false"), "needs a `false` executable")
class Broken(unittest.TestCase):
    def test_broken_browser_is_a_gate_per_set(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        work, env, _draft = make_work(tmp, 2)
        r = run_brand("build", work, env={**env, "BRAND_IDENTITY_BROWSER": shutil.which("false")})
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        for sid in "AB":
            ids = {f["id"] for f in identity(work, sid)["audit"]["findings"]}
            self.assertIn("card.render-error", ids, sid)
        self.assertIn("board: failed:", r.stdout)
        js = run_brand("build", work, "--json", env={**env, "BRAND_IDENTITY_BROWSER": shutil.which("false")})
        self.assertNotIn("Traceback", js.stderr)
        self.assertTrue(build_info(js)["board"]["error"], js.stdout)

    @unittest.skipUnless(HAS_BROWSER, "no Chromium-based browser")
    def test_failed_card_render_redraws_on_the_next_build(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        work, env, draft = make_work(tmp, 2)
        cold = run_brand("build", work, "--json", env=env)
        self.assertEqual(cold.returncode, 0, cold.stdout + cold.stderr)
        draft["sets"][0]["identity"]["set"]["name"] += " II"  # set A's card inputs change
        write_draft(work, draft)
        broken = run_brand("build", work, "--json", env={**env, "BRAND_IDENTITY_BROWSER": shutil.which("false")})
        self.assertEqual(broken.returncode, 1, broken.stdout + broken.stderr)
        fixed = run_brand("build", work, "--json", env=env)
        self.assertEqual(fixed.returncode, 0, fixed.stdout + fixed.stderr)
        self.assertEqual(card_renders(fixed)["sets/A/card.png"], 1, fixed.stdout)


@unittest.skipUnless(HAS_BROWSER, "no Chromium-based browser")
class Revert(unittest.TestCase):
    def test_card_drawn_by_a_one_set_build_is_redrawn_after_a_revert(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        work, env, _draft = make_work(tmp, 3)
        r = run_brand("build", work, "--json", env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        pal = os.path.join(work, "sets", "A", "palette.json")
        with open(pal, encoding="utf-8") as fh:
            orig = fh.read()
        edited = json.loads(orig)
        edited["modes"]["light"]["primary"] = "#123456"
        with open(pal, "w", encoding="utf-8") as fh:
            json.dump(edited, fh, indent=2)
        sets_b = run_brand("build", work, "--sets", "B", "--json", env=env)
        self.assertEqual(card_renders(sets_b)["sets/A/card.png"], 1, sets_b.stdout)  # the board drew A's edit
        with open(pal, "w", encoding="utf-8") as fh:
            fh.write(orig)
        full = run_brand("build", work, "--json", env=env)
        self.assertEqual(full.returncode, 0, full.stdout + full.stderr)
        self.assertEqual(card_renders(full)["sets/A/card.png"], 1, full.stdout)


@unittest.skipUnless(HAS_BROWSER, "no Chromium-based browser")
class OneBrowserPerBuild(unittest.TestCase):
    """An in-process build draws every card, the board and the review in one browser session."""

    def setUp(self):
        import fake_components
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.work, _env, _draft = make_work(self.tmp, 3)
        fake_components.offline()
        self.addCleanup(fake_components.restore)
        import browserlib
        browserlib.close_sessions()  # a session left by an earlier in-process render: the build starts cold

    def build(self):
        """(exit code, `_build` of the JSON, browser launches) of one in-process `brand.py build WORK --json`."""
        import brand
        import browserlib
        before = len(browserlib.LAUNCHES)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), mock.patch.object(browserlib, "prestart",
                                                                wraps=browserlib.prestart) as prestart:
            code = brand.main(["build", self.work, "--json"])
        self.assertIsNone(browserlib._SESSION, "brand._main did not close the render session")
        return code, json.loads(buf.getvalue())["_build"], len(browserlib.LAUNCHES) - before, prestart.call_count

    def test_cold_build_starts_one_browser_and_a_noop_build_none(self):
        code, info, launches, prestarts = self.build()
        self.assertEqual(code, 0, info)
        self.assertEqual(sorted(info["rendered"]), ["board.png", "review.png", "sets/A/card.png", "sets/B/card.png",
                                                    "sets/C/card.png"])
        self.assertEqual(launches, 1)
        self.assertEqual(prestarts, 1)
        code, info, launches, prestarts = self.build()
        self.assertEqual(code, 0, info)
        self.assertEqual(info["rendered"], [])
        self.assertEqual(launches, 0)
        self.assertEqual(prestarts, 0)


@unittest.skipUnless(HAS_BROWSER, "no Chromium-based browser")
class CardsTogether(unittest.TestCase):
    """An in-process build draws its stale cards with one render_png.render_many call (one job per set). A card that
    cannot be drawn is that set's card.render-error gate only; a card whose probe gives a gate is drawn a second time
    (to show its failure), after the first round, in a call of its own."""

    def setUp(self):
        import fake_components
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.work, _env, _draft = make_work(self.tmp, 3)
        fake_components.offline()
        self.addCleanup(fake_components.restore)
        import browserlib
        browserlib.close_sessions()
        self.addCleanup(browserlib.close_sessions)

    def build(self, change):
        """(exit code, `build --json` output, [set ids of the card jobs of each render_many call]) of one in-process
        build whose render_png.render_many results pass through change(set id, round, result)."""
        import brand
        real, calls = render_png.render_many, []

        def wrapped(jobs):
            cards = [os.path.basename(os.path.dirname(j["html"])) if j["html"].endswith("card.html") else None
                     for j in jobs]
            if any(cards):
                calls.append([c for c in cards if c])
            return [r if sid is None else change(sid, len(calls), r) for sid, r in zip(cards, real(jobs))]
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), mock.patch.object(render_png, "render_many", wrapped):
            code = brand.main(["build", self.work, "--json"])
        return code, json.loads(buf.getvalue()), calls

    def test_a_card_that_cannot_be_drawn_does_not_stop_the_others(self):
        def b_fails(sid, _round, r):
            return RuntimeError("could not render the card of set B") if sid == "B" else r
        code, out, calls = self.build(b_fails)
        self.assertEqual(code, 1, out)
        self.assertEqual(calls, [["A", "B", "C"]])  # one call, one card job per set
        renders = Counter(p for p in out["_build"]["rendered"] if p.endswith("card.png"))
        self.assertEqual(renders, {"sets/A/card.png": 1, "sets/C/card.png": 1})  # B's card was not drawn
        for sid in "AC":
            self.assertTrue(os.path.isfile(os.path.join(self.work, "sets", sid, "card.png")), sid)
            self.assertTrue(identity(self.work, sid)["audit"]["passed"], sid)
        ids = {f["id"] for f in identity(self.work, "B")["audit"]["findings"]}
        self.assertIn("card.render-error", ids)
        self.assertIn("could not render the card of set B", json.dumps(identity(self.work, "B")["audit"]))
        self.assertTrue(os.path.isfile(os.path.join(self.work, "board.png")))

    def test_a_card_whose_probe_fails_is_drawn_again(self):
        def b_overflows(sid, rnd, r):
            if sid == "B" and rnd == 1 and isinstance(r, dict):
                return {**r, "overflow": ["p.mech: fake overflow"]}
            return r
        code, out, calls = self.build(b_overflows)
        self.assertEqual(code, 1, out)
        self.assertEqual(calls, [["A", "B", "C"], ["B"]])
        renders = Counter(p for p in out["_build"]["rendered"] if p.endswith("card.png"))
        self.assertEqual(renders, {"sets/A/card.png": 1, "sets/B/card.png": 2, "sets/C/card.png": 1})
        ids = {f["id"] for f in identity(self.work, "B")["audit"]["findings"]}
        self.assertIn("text-overflow", ids)
        with open(os.path.join(self.work, "sets", "B", "card.html"), encoding="utf-8") as fh:
            self.assertIn("fake overflow", fh.read())  # the second drawing shows the card's own failure

    def test_a_drawing_call_that_raises_is_every_card_s_own_gate(self):
        # an exception from render_many as a whole (a bug, not one job's error) is each card's card.render-error,
        # as one card's error was before the cards were drawn together: the build still ends with its summary
        import brand
        real = render_png.render_many

        def broken(jobs):
            if any(j["html"].endswith("card.html") for j in jobs):
                raise TypeError("the batch machinery broke")
            return real(jobs)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), mock.patch.object(render_png, "render_many", broken):
            code = brand.main(["build", self.work, "--json"])
        self.assertEqual(code, 1)
        out = json.loads(buf.getvalue())
        self.assertIn("_build", out)
        for sid in "ABC":
            audit = identity(self.work, sid)["audit"]
            self.assertIn("card.render-error", {f["id"] for f in audit["findings"]}, sid)
            self.assertIn("the batch machinery broke", json.dumps(audit), sid)

    def test_cards_call_that_raises_is_every_stale_card_s_own_gate(self):
        # pipeline's own guard around identity_card.render_many (which catches render_many's errors itself)
        import brand
        import identity_card
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), mock.patch.object(identity_card, "render_many",
                                                                side_effect=TypeError("the cards call broke")):
            code = brand.main(["build", self.work, "--json"])
        self.assertEqual(code, 1)
        out = json.loads(buf.getvalue())
        self.assertIn("_build", out)
        for sid in "ABC":
            audit = identity(self.work, sid)["audit"]
            self.assertIn("card.render-error", {f["id"] for f in audit["findings"]}, sid)
            self.assertIn("the cards call broke", json.dumps(audit), sid)


@unittest.skipUnless(HAS_BROWSER, "no Chromium-based browser")
class TwoBuildsAtOnce(unittest.TestCase):
    def test_two_processes_build_at_the_same_time(self):
        procs = []
        for _ in range(2):
            tmp = tempfile.mkdtemp()
            self.addCleanup(shutil.rmtree, tmp, True)
            work, env, _draft = make_work(tmp, 1)
            procs.append(subprocess.Popen([sys.executable, BRAND, "build", work], env=env, stdout=subprocess.PIPE,
                                          stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True))
        for p in procs:
            out, err = p.communicate(timeout=300)
            self.assertEqual(p.returncode, 0, out + err)


if __name__ == "__main__":
    unittest.main()
