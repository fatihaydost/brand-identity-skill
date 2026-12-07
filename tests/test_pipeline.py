"""End-to-end tests for skills/brand-identity/scripts/pipeline.py (`brand.py build`, `mix`) with offline fixture fonts.

Needs a Chromium-based browser for the card render; skipped when none is installed.
"""
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "skills", "brand-identity", "scripts")
sys.path.insert(0, SCRIPTS)
sys.path.append(os.path.join(ROOT, "tools"))

import bench_build  # noqa: E402
import render_png  # noqa: E402
import pipeline  # noqa: E402
import identitylib  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_build_incremental import run_brand, write_draft  # noqa: E402
from test_typelib import no_wght_font  # noqa: E402

HAS_BROWSER = bool(render_png.find_browser())
ARVO = os.path.join(ROOT, "tests", "fixtures", "fonts", "Arvo-Regular.ttf")


def offline_sets(n=2):
    """sets.example.json with every face pointed at a fixture file (no downloads)."""
    return bench_build.offline_draft(n)


@unittest.skipUnless(HAS_BROWSER, "no Chromium-based browser")
class Build(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "brand.py"), "init", "Ferrow", "--sets", "2",
                            "--langs", "en", "--numbers"], cwd=self.tmp, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.work = os.path.join(self.tmp, "brand-identity", "ferrow")
        with open(os.path.join(self.work, "sets.json"), "w", encoding="utf-8") as fh:
            json.dump(offline_sets(), fh)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_build_writes_audited_identities_and_board(self):
        states, board, _ = pipeline.run_build(self.work, site=False)
        self.assertEqual(sorted(states), ["A", "B"])
        for sid in ("A", "B"):
            with open(os.path.join(self.work, "sets", sid, "identity.json"), encoding="utf-8") as fh:
                ident = json.load(fh)
            self.assertEqual(ident["audit"]["schema"], "brand-identity/audit@1")
            self.assertTrue(ident["derived"][0]["inputs_sha256"])
            self.assertTrue(os.path.isfile(os.path.join(self.work, "sets", sid, "palette.json")))
            self.assertTrue(os.path.isfile(os.path.join(self.work, "sets", sid, "type", "fonts.json")))
            self.assertTrue(os.path.isfile(os.path.join(self.work, "sets", sid, "card.png")))
        for key in ("board", "review", "table"):
            self.assertTrue(os.path.isfile(board[key]), key)
        # brief fields reach the identity
        self.assertEqual(states["A"]["ident"]["brand"]["name"], "Ferrow")

    def test_failed_component_still_gets_a_failed_card(self):
        import logo_audit
        from unittest import mock
        real = logo_audit.build_set

        def fake_build_set(rec, *a, **kw):
            if rec["id"] == "B":
                raise RuntimeError("boom")
            return real(rec, *a, **kw)

        with mock.patch("logo_audit.build_set", side_effect=fake_build_set):
            states, _, _ = pipeline.run_build(self.work, site=False)
        self.assertIn("logo.error", {f["id"] for f in states["B"]["final"]})
        with open(os.path.join(self.work, "sets", "B", "card.html"), encoding="utf-8") as fh:
            self.assertIn("is-failed", fh.read())
        self.assertFalse([f for f in states["A"]["final"] if f["severity"] == "gate"])

    def test_set_failing_before_its_files_still_finishes(self):
        """B raises before palette.json or type/fonts.json exist; C's axes are not numbers."""
        from unittest import mock
        draft = offline_sets(3)
        draft["sets"][2]["identity"]["axes"] = {"warm_cool": "x", "quiet_loud": 1}
        with open(os.path.join(self.work, "sets.json"), "w", encoding="utf-8") as fh:
            json.dump(draft, fh)
        real = pipeline._keep_checks

        def fake_keep_checks(ident, work):
            if ident["set"]["id"] == "B":
                raise RuntimeError("early")
            return real(ident, work)

        with mock.patch("pipeline._keep_checks", side_effect=fake_keep_checks):
            states, _, _ = pipeline.run_build(self.work, site=False)
        self.assertFalse(os.path.exists(os.path.join(self.work, "sets", "B", "palette.json")))
        self.assertIn("build.error", {f["id"] for f in states["B"]["final"]})
        self.assertTrue([f for f in states["C"]["final"] if f["severity"] == "gate"])
        self.assertFalse([f for f in states["A"]["final"] if f["severity"] == "gate"])

    def test_board_skips_a_malformed_set(self):
        pipeline.run_build(self.work, site=False)
        with open(os.path.join(self.work, "sets", "B", "palette.json"), "w", encoding="utf-8") as fh:
            fh.write("{not json")
        import identity_board
        board = identity_board.render(self.work)
        self.assertIn("board.set-unreadable", {f["id"] for f in board["board_findings"]})

    def test_text_in_symbol_is_a_gate(self):
        draft = offline_sets(1)
        draft["sets"][0]["symbol_svg"] = '<svg viewBox="0 0 100 100"><text x="10" y="50">F</text></svg>'
        with open(os.path.join(self.work, "sets.json"), "w", encoding="utf-8") as fh:
            json.dump(draft, fh)
        states, _, _ = pipeline.run_build(self.work, sets=["A"], site=False)
        gates = [f for f in states["A"]["final"] if f["severity"] == "gate"]
        self.assertTrue(gates, "a <text> element in the symbol must fail the set")

    def test_mix_adds_a_set(self):
        pipeline.run_build(self.work, site=False)
        import argparse
        import contextlib
        import io
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = pipeline.cli_mix(argparse.Namespace(work=self.work, parts=["A:logo", "A:type", "B:palette"],
                                                       as_id="D"))
        self.assertIn(code, (0, 1))
        with open(os.path.join(self.work, "sets", "D", "identity.json"), encoding="utf-8") as fh:
            ident = json.load(fh)
        self.assertIn("cohesion.mixed", {f["id"] for f in ident["audit"]["findings"]})
        self.assertEqual(ident["set"]["differs_by"], "")
        lines = out.getvalue().splitlines()
        self.assertIn("warn cohesion.mixed: set D mixes parts (logo from A, type from A, palette from B); the "
                      "mechanism may no longer hold", lines)
        self.assertFalse([ln for ln in lines if "then:" in ln], lines)  # the order is next's alone
        import workflow
        step = workflow.next_step(self.work)
        self.assertEqual((step.command, step.why), (f"build {shlex.quote(self.work)} --sets D",
                                                    "write set D's differs_by in sets.json first (document language)"))
        # the build next asks for keeps the warning: the mix is recorded in the draft
        with open(os.path.join(self.work, "sets.json"), encoding="utf-8") as fh:
            draft = json.load(fh)
        draft["sets"][-1]["identity"]["set"]["differs_by"] = "Warmer than the field."
        with open(os.path.join(self.work, "sets.json"), "w", encoding="utf-8") as fh:
            json.dump(draft, fh)
        states, _board, _site = pipeline.run_build(self.work, ["D"], site=False)
        self.assertIn("cohesion.mixed", {f["id"] for f in states["D"]["final"]})
        with open(os.path.join(self.work, "sets", "D", "identity.json"), encoding="utf-8") as fh:
            self.assertIn("cohesion.mixed", {f["id"] for f in json.load(fh)["audit"]["findings"]})


class MixDraftError(unittest.TestCase):
    def test_a_draft_that_cannot_be_mapped_is_an_error_line(self):
        import argparse
        import contextlib
        import io
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        draft = offline_sets(3)
        draft["sets"][2]["identity"]["set"]["id"] = "../x"
        write_draft(tmp, draft)
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            code = pipeline.cli_mix(argparse.Namespace(work=tmp, parts=["A:logo", "A:type", "B:palette"],
                                                       as_id="D"))
        self.assertEqual(code, 2)
        self.assertIn("error: ", err.getvalue())
        self.assertIn("sets[2].identity.set.id", err.getvalue())

    def mix(self, draft, *parts, as_id="D"):
        """cli_mix on a fresh folder holding draft: (exit code, stderr, sets.json bytes before, after)."""
        import argparse
        import contextlib
        import io
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        write_draft(tmp, draft)
        path = os.path.join(tmp, "sets.json")
        with open(path, "rb") as fh:
            before = fh.read()
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            code = pipeline.cli_mix(argparse.Namespace(work=tmp, parts=list(parts), as_id=as_id))
        with open(path, "rb") as fh:
            after = fh.read()
        return code, err.getvalue(), before, after

    def test_a_wrong_id_elsewhere_writes_nothing(self):
        draft = offline_sets(3)
        draft["sets"][2]["identity"]["set"]["id"] = "cc"
        code, err, before, after = self.mix(draft, "A:logo", "B:palette")
        self.assertEqual(code, 2)
        self.assertIn("sets[2].identity.set.id", err)
        self.assertEqual(after, before)

    def test_a_27th_set_is_an_error_line(self):
        draft = offline_sets(1)
        one = draft["sets"][0]
        draft["sets"] = []
        for i in range(26):  # A..Y, then Y again: Z is free, but the draft already holds the most sets
            entry = json.loads(json.dumps(one))
            entry["identity"]["set"]["id"] = chr(ord("A") + min(i, 24))
            draft["sets"].append(entry)
        code, err, before, after = self.mix(draft, "A:logo", "B:palette", as_id="Z")
        self.assertEqual(code, 2)
        self.assertNotIn("Traceback", err)
        self.assertTrue(err.startswith("error: "), err)
        self.assertEqual(after, before)


class MixEntry(unittest.TestCase):
    def test_mixed_set_has_no_tool_written_differs_by(self):
        draft = offline_sets(2)
        by_id = {e["identity"]["set"]["id"]: e for e in draft["sets"]}
        base_name = by_id["A"]["identity"]["set"]["name"]
        entry = pipeline.mix_entry(by_id, {"logo": "A", "palette": "B"}, "D")
        self.assertEqual(entry["identity"]["set"]["differs_by"], "")
        self.assertEqual(entry["identity"]["set"]["name"], f"{base_name} (mix)")
        self.assertEqual(entry["identity"]["set"]["id"], "D")
        self.assertEqual(entry["identity"]["set"]["mixed_from"], {"logo": "A", "palette": "B"})

class TypeWithoutWeightAxis(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bi-nowght-")
        self.env = mock.patch.dict(os.environ, {"XDG_CACHE_HOME": os.path.join(self.tmp, "cache")})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_build_type_resolves_a_font_without_wght(self):
        vf = no_wght_font(self.tmp)
        set_dir = os.path.join(self.tmp, "set")
        face = {"family": "NoWght", "source": "user", "license": "OFL-1.1", "file": vf,
                "weights": [400, 700], "location": {}}
        ident = {"type": {"display": face, "text": dict(face)}, "brand": {"languages": ["en"]},
                 "components": {"type": {"mode": "new"}}}
        findings = pipeline.build_type(set_dir, ident)
        ids = {f["id"] for f in findings}
        self.assertEqual([i for i in ids if i.endswith((".resolve", ".audit"))], [])
        self.assertIn("type.display+text.weights", ids)
        with open(os.path.join(set_dir, "type", "fonts.json"), encoding="utf-8") as fh:
            fonts = json.load(fh)
        self.assertEqual(sorted(fonts), ["display", "text"])
        self.assertTrue(os.path.isfile(fonts["display"]["file"]))
        self.assertTrue(os.path.basename(fonts["display"]["file"]).startswith("NoWght-"))


class Critique(unittest.TestCase):
    def test_logo_with_text_is_a_gate_and_cwd_untouched(self):
        import argparse
        with tempfile.TemporaryDirectory() as tmp:
            logo = os.path.join(tmp, "logo.svg")
            with open(logo, "w") as fh:
                fh.write('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><text x="5" y="50">X</text></svg>')
            cwd = os.getcwd()
            os.chdir(tmp)
            try:
                code = pipeline.cli_critique(argparse.Namespace(site=None, logo=logo, fonts=None, palette=None,
                                                                langs="en", full=False))
            finally:
                os.chdir(cwd)
            self.assertEqual(code, 1)
            self.assertFalse(os.path.exists(os.path.join(tmp, "site")))

    def test_rel_falls_back_to_file_url_across_drives(self):
        import logo_audit
        from unittest import mock
        with mock.patch("os.path.relpath", side_effect=ValueError("path is on mount 'C:', start on mount 'D:'")):
            self.assertTrue(logo_audit._rel("/x/logo.svg", "/y").startswith("file:///"))

    def test_palette_audit_runs(self):
        import argparse
        ex = os.path.join(ROOT, "skills", "brand-identity", "templates", "palette.example.json")
        code = pipeline.cli_critique(argparse.Namespace(site=None, logo=None, fonts=None, palette=ex, langs="en",
                                                        full=False))
        self.assertIn(code, (0, 1))


class CritiqueFolder(unittest.TestCase):
    A = "file:///home/user/projects/clients/acme/site-v1/index.html"
    B = "file:///home/user/projects/clients/acme/site-v2/index.html"

    def test_inputs_sharing_40_characters_get_different_folders(self):
        self.assertNotEqual(pipeline.critique_slug(self.A), pipeline.critique_slug(self.B))

    def test_same_input_same_folder(self):
        self.assertEqual(pipeline.critique_slug(self.A), pipeline.critique_slug(self.A))

    def test_name_is_short_and_safe(self):
        for s in (self.A, "https://example.com/a", "C:\\Sites\\x.html", ""):
            name = pipeline.critique_slug(s)
            self.assertRegex(name, r"^[a-z0-9-]+$")
            self.assertLessEqual(len(name), 49)
        self.assertTrue(pipeline.critique_slug("https://example.com/a").startswith("example-com-"))


class Slug(unittest.TestCase):
    def test_turkish_and_accents_fold(self):
        sys.path.insert(0, SCRIPTS)
        import brand
        self.assertEqual(brand.slugify("Şişdağı Çay"), "sisdagi-cay")
        self.assertEqual(brand.slugify("Café Øresund"), "cafe-oresund")


class Defaults(unittest.TestCase):
    def test_font_and_tag_matches(self):
        ident = {"type": {"display": {"family": "Fraunces"}, "text": {"family": "Inter"}},
                 "logo": {"tags": ["spark"]}, "defaults_used": [{"id": "inter-text", "why": "user asked for Inter"}]}
        hits = pipeline.defaults_matches(ident, None)
        self.assertIn("fraunces-display", hits)
        self.assertIn("spark", hits)
        ids = {f["id"] for f in pipeline.defaults_findings(ident, hits)}
        self.assertIn("default.fraunces-display", ids)
        self.assertNotIn("default.inter-text", ids)

    def test_default_reason_takes_an_entry_id_or_a_tag(self):
        ident = {"defaults_used": [{"id": "logo-hexagon-nodes", "why": "w"}]}
        self.assertEqual(identitylib.default_reason(ident, "hexagon-nodes")["why"], "w")
        self.assertIsNone(identitylib.default_reason(ident, "radial-swirl"))

    def test_competitor_colour_too_close(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "site"))
            with open(os.path.join(tmp, "site", "competitors.json"), "w") as fh:
                json.dump({"sites": [{"host": "pando.ai", "status": "ok", "roles": {"primary": "#003d31"}},
                                     {"host": "parked.example", "status": "parked", "roles": {"primary": "#255032"}}]},
                          fh)
            ident = {"components": {"palette": {"mode": "new"}}}
            near = pipeline.competitor_findings(tmp, ident, {"brand": [{"name": "Ink", "hex": "#255032"}]})
            far = pipeline.competitor_findings(tmp, ident, {"brand": [{"name": "Ink", "hex": "#3d5d2a"}]})
            kept = pipeline.competitor_findings(tmp, {"components": {"palette": {"mode": "keep"}}},
                                                {"brand": [{"name": "Ink", "hex": "#255032"}]})
        self.assertEqual([f["id"] for f in near], ["cohesion.competitor-colour"])
        self.assertEqual(far, [])
        self.assertEqual(kept, [])

    def test_cohesion_close_sets(self):
        out = pipeline.cohesion_findings({"A": {"axes": {"warm_cool": 1, "quiet_loud": 0}, "hits": []},
                                          "B": {"axes": {"warm_cool": 0, "quiet_loud": 1}, "hits": ["x"]}})
        self.assertEqual([f["id"] for f in out], ["cohesion.sets-close"])


@unittest.skipUnless(HAS_BROWSER, "no Chromium-based browser")
class RefreshSourceFromBrief(unittest.TestCase):
    """type=refresh without a source: the contract names the field once per set; a source given in the brief (by
    `init --force` or by hand) reaches the identity before it is checked, so the next build passes."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        cache = os.path.join(self.tmp, "xdg-cache")
        os.makedirs(cache)
        self.env = {**os.environ, "XDG_CACHE_HOME": cache}
        r = run_brand("init", "Ferrow", "--sets", "2", "--langs", "en", "--numbers", "--state", "type=refresh",
                      env=self.env, cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.work = os.path.join(self.tmp, "brand-identity", "ferrow")
        write_draft(self.work, offline_sets())

    def _brief(self, edit):
        path = os.path.join(self.work, "brief.json")
        with open(path, encoding="utf-8") as fh:
            brief = json.load(fh)
        edit(brief)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(brief, fh)

    def test_missing_source_is_one_gate_per_set(self):
        r = run_brand("build", self.work, env=self.env)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout.count("components.type.source"), 2)        # one line for A, one for B
        self.assertNotIn("identity.sync", r.stdout)

    def test_source_added_with_init_force_builds_at_once(self):                # the flow of issue #9
        run_brand("init", "Ferrow", "--sets", "2", "--langs", "en", "--numbers", "--force",
                  "--source", f"type={ARVO}", env=self.env, cwd=self.tmp)
        r = run_brand("build", self.work, env=self.env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_source_written_into_brief_json_by_hand_builds_at_once(self):
        self._brief(lambda b: b["sources"].__setitem__("type", ARVO))
        r = run_brand("build", self.work, env=self.env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_brief_that_is_not_json_fails_the_sets_not_the_command(self):
        with open(os.path.join(self.work, "brief.json"), "w", encoding="utf-8") as fh:
            fh.write("{")
        r = run_brand("build", self.work, env=self.env)
        self.assertEqual(r.returncode, 1)
        self.assertIn("identity.sync: brief:", r.stdout)
        self.assertNotIn("Traceback", r.stderr)
        self.assertTrue(os.path.isfile(os.path.join(self.work, "board.png")))



class PaletteInProcess(unittest.TestCase):
    """pipeline.build_palette builds and audits the palette in this process (no browser needed)."""

    def setUp(self):
        self.work = tempfile.mkdtemp(prefix="bi-palproc-")
        self.addCleanup(shutil.rmtree, self.work, True)
        self.set_dir = os.path.join(self.work, "sets", "A")
        os.makedirs(self.set_dir)
        with open(os.path.join(ROOT, "skills", "brand-identity", "templates", "sets.example.json"),
                  encoding="utf-8") as fh:
            self.partial = json.load(fh)["sets"][0]["palette"]
        self.ident = {"palette": "palette.json", "components": {"palette": {"mode": "new"}}}

    def test_no_child_process(self):
        set_dir, ident, partial, work = self.set_dir, self.ident, self.partial, self.work
        with mock.patch("subprocess.run", side_effect=AssertionError("child process")), \
             mock.patch("subprocess.Popen", side_effect=AssertionError("child process")):
            pal, findings = pipeline.build_palette(set_dir, ident, partial, work)
        self.assertTrue(pal["modes"]["dark"])
        with open(os.path.join(set_dir, "palette.json"), encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["audit"]["schema"], "brand-identity/audit@1")
        self.assertFalse(os.path.exists(os.path.join(set_dir, ".palette.partial.json")))

    def test_a_bad_option_is_one_gate(self):
        set_dir, ident, partial, work = self.set_dir, self.ident, self.partial, self.work
        ident["palette_build"] = {"neutral_chroma": 0.9}
        pal, findings = pipeline.build_palette(set_dir, ident, partial, work)
        self.assertIsNone(pal)
        self.assertEqual([f["id"] for f in findings], ["palette.build"])


class BoardLines(unittest.TestCase):
    """pipeline.board_lines: the board path relative to cwd and absolute; a warning in the system temp folder."""

    def setUp(self):
        root = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root, True)
        self.project = os.path.join(root, "project")
        self.systmp = os.path.join(root, "systmp")
        os.makedirs(self.project)
        os.makedirs(self.systmp)

    def board(self, work):
        return {"review": os.path.join(work, "review.png"), "board": os.path.join(work, "board.png"),
                "table": os.path.join(work, "table.md")}

    def test_board_line_has_relative_and_absolute_path(self):
        work = os.path.join(self.project, "brand-identity", "ferrow")
        lines = pipeline.board_lines(work, self.board(work), cwd=self.project, tmp=self.systmp)
        rel = os.path.join("brand-identity", "ferrow")
        self.assertEqual(lines, [
            f"review: {os.path.join(rel, 'review.png')}",
            f"board: {os.path.join(rel, 'board.png')} · {os.path.join(work, 'board.png')} · "
            f"table: {os.path.join(rel, 'table.md')}"])

    def test_work_outside_cwd_prints_the_absolute_path_only(self):
        work = os.path.join(self.project, "brand-identity", "ferrow")
        cwd = os.path.join(self.project, "elsewhere")
        lines = pipeline.board_lines(work, self.board(work), cwd=cwd, tmp=self.systmp)
        self.assertEqual(lines, [
            f"review: {os.path.join(work, 'review.png')}",
            f"board: {os.path.join(work, 'board.png')} · table: {os.path.join(work, 'table.md')}"])
        self.assertFalse(any(".." in x for x in lines), lines)

    def test_temp_work_folder_warns(self):
        work = os.path.join(self.systmp, "brand-identity", "ferrow")
        lines = pipeline.board_lines(work, self.board(work), cwd=self.systmp, tmp=self.systmp)
        self.assertEqual(len(lines), 3, lines)
        self.assertEqual(lines[2], f"warn work.temporary: the work folder is in the system temp directory "
                                   f"({self.systmp}); the user cannot find it there. Copy board.png (and any sheet "
                                   f"you want an opinion on) into the user's project and give that path.")

    @unittest.skipIf(os.name == "nt", "symlinks need privileges on Windows")
    def test_symlink_into_temp_still_warns(self):
        real = os.path.join(self.systmp, "ferrow")
        os.makedirs(real)
        work = os.path.join(self.project, "ferrow")
        os.symlink(real, work)
        lines = pipeline.board_lines(work, self.board(work), cwd=self.project, tmp=self.systmp)
        self.assertTrue(lines[-1].startswith("warn work.temporary: "), lines)

    def test_path_with_spaces_and_non_ascii_is_printed_whole(self):
        work = os.path.join(self.project, "Marka Kimliği", "çay ocağı")
        lines = pipeline.board_lines(work, self.board(work), cwd=self.project, tmp=self.systmp)
        rel = os.path.join("Marka Kimliği", "çay ocağı", "board.png")
        self.assertEqual(lines[1], f"board: {rel} · {os.path.join(work, 'board.png')} · "
                                   f"table: {os.path.join('Marka Kimliği', 'çay ocağı', 'table.md')}")

    def test_no_warning_in_a_project_folder(self):
        work = os.path.join(self.project, "brand-identity", "ferrow")
        lines = pipeline.board_lines(work, self.board(work), cwd=self.project, tmp=self.systmp)
        self.assertFalse([x for x in lines if "work.temporary" in x], lines)

    def test_board_error_prints_no_path_lines(self):
        work = os.path.join(self.systmp, "brand-identity", "ferrow")
        self.assertEqual(pipeline.board_lines(work, {"error": "RuntimeError: boom"}, cwd=self.systmp,
                                              tmp=self.systmp), [])


if __name__ == "__main__":
    unittest.main()
