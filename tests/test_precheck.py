"""Tests for skills/brand-identity/scripts/precheck.py: `brand.py validate WORK`, every draft, brief, palette and
font-name problem in one run, without a browser."""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "skills", "brand-identity", "scripts")
TEMPLATES = os.path.join(ROOT, "skills", "brand-identity", "templates")
BRAND = os.path.join(SCRIPTS, "brand.py")
OUTFIT = os.path.join(ROOT, "tests", "fixtures", "fonts", "Outfit[wght].ttf")
sys.path.insert(0, SCRIPTS)

import brand  # noqa: E402
import precheck  # noqa: E402

HEAVY = ("fontTools", "pathops", "uharfbuzz", "browserlib", "render_png")


def example_draft():
    with open(os.path.join(TEMPLATES, "sets.example.json"), encoding="utf-8") as fh:
        return json.load(fh)


def write_json(path, data):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh)


def run_main(*argv):
    """brand.main in this process: (exit code, stdout)."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = brand.main(list(argv))
    return code, out.getvalue()


def run_brand(*args, env=None):
    env = {**os.environ, "BRAND_IDENTITY_BROWSER": "/nonexistent", **(env or {})}
    return subprocess.run([sys.executable, BRAND, *args], capture_output=True, text=True, env=env,
                          stdin=subprocess.DEVNULL, timeout=120)


def snapshot(root):
    """Relative path -> (st_mtime_ns, st_size) for every file and folder under root."""
    out = {}
    for d, dirs, files in os.walk(root):
        for name in dirs + files:
            p = os.path.join(d, name)
            st = os.stat(p)
            out[os.path.relpath(p, root)] = (st.st_mtime_ns, st.st_size)
    return out


def summary_line(text):
    lines = [ln for ln in text.splitlines() if ln.startswith("validate: ")]
    return lines[0] if len(lines) == 1 else None


class ValidateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bi-precheck-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def init(self, *extra):
        """`brand.py init Ferrow --sets 3` in the temporary folder with the example draft as sets.json."""
        code, _ = run_main("init", "Ferrow", "--sets", "3", "--langs", "en", "--numbers", "--root", self.tmp, *extra)
        self.assertEqual(code, 0)
        self.work = os.path.join(self.tmp, "ferrow")
        self.draft = example_draft()
        self.write_draft()
        return self.work

    def write_draft(self):
        write_json(os.path.join(self.work, "sets.json"), self.draft)

    def entry(self, sid):
        return next(e for e in self.draft["sets"] if e["identity"]["set"]["id"] == sid)

    def gates(self, problems):
        return [p for p in problems if p["severity"] == "gate"]

    def test_three_errors_in_three_places_come_in_one_run(self):
        work = self.init()
        self.entry("A")["identity"]["type"]["display"]["family"] = ""
        self.entry("B")["identity"]["logo"]["clear_space"] = "x"
        self.write_draft()
        with open(os.path.join(work, "brief.json"), encoding="utf-8") as fh:
            brief = json.load(fh)
        brief["languages"] = "en"
        write_json(os.path.join(work, "brief.json"), brief)

        problems = precheck.validate(work)
        gates = self.gates(problems)
        self.assertEqual(len(gates), 3, gates)
        got = {(p["set"], p["id"], p["message"].split(":")[0]) for p in gates}
        self.assertEqual(got, {("A", "identity.contract", "type.display.family"),
                               ("B", "identity.contract", "logo.clear_space"),
                               (None, "brief.contract", "languages")})

        code, out = run_main("validate", work)
        self.assertEqual(code, 1)
        self.assertIn("A gate identity.contract: type.display.family: ", out)
        self.assertIn("B gate identity.contract: logo.clear_space: ", out)
        self.assertIn("- gate brief.contract: languages: ", out)
        self.assertEqual(summary_line(out), "validate: 3 gate, 0 warn")

        code, out = run_main("validate", work, "--json")
        data = json.loads(out)
        self.assertEqual(code, 1)
        self.assertFalse(data["ok"])
        self.assertEqual(data["counts"], {"gate": 3, "warn": 0})
        self.assertEqual(len(data["problems"]), 3)

    def test_unknown_family_is_a_gate_and_names_the_field(self):
        work = self.init()
        self.entry("B")["identity"]["type"]["text"]["family"] = "Intr"
        self.write_draft()
        problems = precheck.validate(work)
        self.assertEqual([(p["set"], p["id"], p["severity"]) for p in problems],
                         [("B", "type.family-unknown", "gate")])
        self.assertIn('type.text.family "Intr" is not in the catalogue', problems[0]["message"])
        code, out = run_main("validate", work)
        self.assertEqual(code, 1)
        self.assertIn('B gate type.family-unknown: type.text.family "Intr" is not in the catalogue', out)

    def test_family_with_a_missing_file_is_a_gate(self):
        work = self.init()
        missing = os.path.join(self.tmp, "no-such-font.ttf")
        self.entry("A")["identity"]["type"]["display"]["file"] = missing
        self.write_draft()
        problems = precheck.validate(work)
        self.assertEqual([(p["set"], p["id"], p["severity"]) for p in problems], [("A", "type.file-missing", "gate")])
        self.assertIn("type.display.file", problems[0]["message"])
        self.assertIn(missing, problems[0]["message"])

    def test_kept_type_with_a_source_file_is_not_checked_against_the_catalogue(self):
        work = self.init("--state", "type=keep", "--source", f"type={OUTFIT}")
        for sid in "ABC":
            ty = self.entry(sid)["identity"]["type"]
            ty["display"]["family"] = "House Grotesk"
            ty["text"]["family"] = "House Grotesk"
        self.write_draft()
        problems = precheck.validate(work)
        self.assertEqual([p for p in problems if p["id"].startswith("type.")], [])

    def test_partial_palette_error_is_one_gate(self):
        work = self.init()
        self.entry("A")["palette"]["brand"][0]["hex"] = "#12"
        self.write_draft()
        problems = precheck.validate(work)
        self.assertEqual([(p["set"], p["id"], p["severity"]) for p in problems], [("A", "palette.contract", "gate")])
        self.assertIn("brand[0].hex", problems[0]["message"])

    def test_missing_palette_of_a_new_palette_is_a_gate(self):
        work = self.init()
        self.entry("A")["palette"] = None
        self.write_draft()
        problems = precheck.validate(work)
        self.assertEqual([(p["set"], p["id"], p["severity"]) for p in problems], [("A", "palette.contract", "gate")])
        self.assertEqual(run_main("validate", work)[0], 1)

    def test_missing_palette_of_no_palette_is_not_a_gate(self):
        work = self.init("--state", "palette=none")
        self.entry("A")["palette"] = None
        self.write_draft()
        self.assertEqual(self.gates(precheck.validate(work)), [])

    def font_file(self, rel, *places):
        """face A.display.file = rel; a copy of the fixture font at rel under each of places."""
        for base in places:
            os.makedirs(os.path.dirname(os.path.join(base, rel)), exist_ok=True)
            shutil.copy(OUTFIT, os.path.join(base, rel))
        self.entry("A")["identity"]["type"]["display"]["file"] = rel
        self.write_draft()

    def in_folder(self, path):
        os.makedirs(path, exist_ok=True)
        old = os.getcwd()
        os.chdir(path)
        self.addCleanup(os.chdir, old)

    def type_problems(self, work):
        return [(p["set"], p["id"], p["severity"]) for p in precheck.validate(work) if p["id"].startswith("type.")]

    def test_relative_file_found_from_both_folders_is_clean(self):
        work = self.init()
        cwd = os.path.join(self.tmp, "cwd")
        self.in_folder(cwd)
        self.font_file(os.path.join("fonts", "Own.ttf"), cwd, os.path.join(work, "sets", "A"))
        self.assertEqual(self.type_problems(work), [])

    def test_relative_file_found_from_one_folder_is_a_warn(self):
        work = self.init()
        self.in_folder(os.path.join(self.tmp, "cwd"))
        self.font_file(os.path.join("fonts", "Own.ttf"), os.path.join(work, "sets", "A"))
        problems = [p for p in precheck.validate(work) if p["id"].startswith("type.")]
        self.assertEqual([(p["set"], p["id"], p["severity"]) for p in problems], [("A", "type.file-relative", "warn")])
        self.assertIn("absolute path", problems[0]["message"])

    def test_relative_file_only_in_the_work_folder_is_a_gate(self):
        work = self.init()
        self.in_folder(os.path.join(self.tmp, "cwd"))
        self.font_file(os.path.join("fonts", "Own.ttf"), work)
        self.assertEqual(self.type_problems(work), [("A", "type.file-missing", "gate")])

    def test_fontshare_face_without_a_file_is_a_gate(self):
        work = self.init()
        face = self.entry("B")["identity"]["type"]["text"]
        face.update({"family": "Aktura", "source": "fontshare", "license": "ITF-FFL-2.0", "file": None})
        self.write_draft()
        problems = [p for p in precheck.validate(work) if p["id"].startswith("type.")]
        self.assertEqual([(p["set"], p["id"], p["severity"]) for p in problems], [("B", "type.file-missing", "gate")])
        self.assertIn("type.text.file", problems[0]["message"])

    def test_site_logo_is_the_kept_logo_source_after_init_force(self):
        """Ruling 1 follow-up: site/logo.svg, brief logo=keep without a source, init --force -> validate sees it."""
        work = self.init("--state", "logo=keep")
        self.assertIn("components.logo.source", [p["message"].split(":")[0] for p in precheck.validate(work)])
        os.makedirs(os.path.join(work, "site"))
        with open(os.path.join(work, "site", "logo.svg"), "w", encoding="utf-8") as fh:
            fh.write('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><circle cx="5" cy="5" r="4"/></svg>')
        code, _ = run_main("init", "Ferrow", "--sets", "3", "--langs", "en", "--numbers", "--root", self.tmp,
                           "--state", "logo=keep", "--force")
        self.assertEqual(code, 0)
        r = run_brand("validate", work)
        self.assertNotIn("Traceback", r.stderr)
        self.assertNotIn("components.logo.source", r.stdout)
        self.assertIsNotNone(summary_line(r.stdout), r.stdout)

    def test_clean_demo_draft_is_ok(self):
        work = os.path.join(self.tmp, "demo")
        shutil.copytree(os.path.join(TEMPLATES, "demo"), work)
        shutil.copy(os.path.join(TEMPLATES, "sets.example.json"), os.path.join(work, "sets.json"))
        self.assertEqual(precheck.validate(work), [])
        code, out = run_main("validate", work)
        self.assertEqual(code, 0)
        self.assertEqual(summary_line(out), "validate: ok (3 sets)")
        code, out = run_main("validate", work, "--json")
        self.assertEqual(json.loads(out), {"ok": True, "counts": {"gate": 0, "warn": 0}, "problems": []})

    # Review Focus 1: a half-made work folder gets one error line or a report, never a traceback.

    def test_broken_sets_json_is_exit_2_with_one_line(self):
        work = self.init()
        with open(os.path.join(work, "sets.json"), "w", encoding="utf-8") as fh:
            fh.write('{"schema": "brand-identity/sets@1", "sets": [')
        self.assertEqual([p["id"] for p in precheck.validate(work)], ["draft.file"])
        r = run_brand("validate", work)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        errors = [ln for ln in (r.stdout + r.stderr).splitlines() if ln.startswith("error:")]
        self.assertEqual(len(errors), 1, r.stdout + r.stderr)
        self.assertIn("invalid JSON", errors[0])
        self.assertIsNone(summary_line(r.stdout))

    def test_missing_sets_json_names_init(self):
        work = self.init()
        os.remove(os.path.join(work, "sets.json"))
        r = run_brand("validate", work)
        self.assertEqual(r.returncode, 2, r.stderr)
        errors = [ln for ln in (r.stdout + r.stderr).splitlines() if ln.startswith("error:")]
        self.assertEqual(len(errors), 1, r.stdout + r.stderr)
        self.assertIn("brand.py init", errors[0])

    def test_set_folder_removed_by_hand_is_not_a_traceback(self):
        work = self.init()
        shutil.rmtree(os.path.join(work, "sets"))
        r = run_brand("validate", work)
        self.assertNotIn("Traceback", r.stderr)
        self.assertIn(r.returncode, (0, 1), r.stderr)
        self.assertIsNotNone(summary_line(r.stdout), r.stdout)

    def test_runs_without_a_browser_and_writes_nothing(self):
        work = self.init()
        self.entry("A")["identity"]["type"]["text"]["family"] = "Intr"  # a problem, so the whole report runs
        self.write_draft()
        before = snapshot(self.tmp)
        r = run_brand("validate", work, env={"PYTHONIOENCODING": "ascii"})
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertEqual(summary_line(r.stdout), "validate: 1 gate, 0 warn")
        self.assertEqual(snapshot(self.tmp), before)

    def test_validate_reports_a_set_that_names_another(self):
        work = self.init()
        self.entry("C")["identity"]["set"]["differs_by"] = "Softer than B in every part."
        self.write_draft()
        hits = [p for p in precheck.validate(work) if p["id"] == "text.other-set"]
        self.assertEqual([(p["set"], p["severity"], p["component"]) for p in hits], [("C", "warn", "cohesion")])

    def test_import_loads_no_heavy_module(self):
        code = (f"import json, sys; sys.path.insert(0, {SCRIPTS!r}); import precheck; "
                "print(json.dumps(sorted(sys.modules)))")
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        loaded = json.loads(r.stdout)
        self.assertEqual([m for m in loaded if m.split(".")[0] in HEAVY], [])


def ident(sid, name, mechanism="", differs_by="", concept="", lang="en"):
    """A minimal identity for set_text_findings: the set's id, name and three text fields, the brand's language."""
    return {"brand": {"doc_lang": lang}, "set": {"id": sid, "name": name, "mechanism": mechanism,
                                                  "differs_by": differs_by}, "logo": {"concept": concept}}


class SetTextTest(unittest.TestCase):
    """precheck.set_text_findings (spec 7.10a.3): each set's text is read alone, on its own card."""

    def ids(self, findings, sid=None):
        return [(f["set"], f["id"]) for f in findings if sid is None or f["set"] == sid]

    def test_text_fields(self):
        self.assertEqual(precheck.TEXT_FIELDS, ("set.mechanism", "set.differs_by", "logo.concept"))

    def test_another_sets_name_is_flagged(self):
        found = precheck.set_text_findings({"A": ident("A", "Harbor"),
                                            "B": ident("B", "Tide", differs_by="Same hexagon as Harbor")})
        self.assertEqual(self.ids(found), [("B", "text.other-set")])
        f = found[0]
        self.assertEqual((f["severity"], f["component"]), ("warn", "cohesion"))
        self.assertIn("set.differs_by", f["message"])

    def test_set_letter_with_apostrophe_is_flagged(self):
        found = precheck.set_text_findings({"A": ident("A", "Liman", lang="tr"),
                                            "B": ident("B", "Gelgit", mechanism="A'daki altıgenin aynısı", lang="tr")})
        self.assertEqual(self.ids(found), [("B", "text.other-set")])
        found = precheck.set_text_findings({"A": ident("A", "Harbor"),
                                            "B": ident("B", "Tide", concept="B’nin altıgeni")})
        self.assertEqual(found, [], "the set's own letter is not counted")
        found = precheck.set_text_findings({"A": ident("A", "Harbor", concept="B’nin altıgeni"),
                                            "B": ident("B", "Tide")})
        self.assertEqual(self.ids(found), [("A", "text.other-set")])

    def test_mid_sentence_set_letter_is_flagged(self):
        found = precheck.set_text_findings({"A": ident("A", "Harbor"),
                                            "B": ident("B", "Tide", differs_by="Softer than A in every part")})
        self.assertEqual(self.ids(found), [("B", "text.other-set")])

    def test_a_letter_counts_only_in_a_set_reference(self):
        """A brand-name letter ("each A's crossbar") is not a set; a set letter counts in "set A", "A's set",
        "as in A", "unlike A", "than A" (and Turkish "A seti", "A'daki")."""
        others = {"A": ident("A", "Harbor"), "C": ident("C", "Night Ride")}
        for text in ("PEDALKA: each A's crossbar is cut short.", "The bowl of the A stays open.",
                     "The D's bowl and the E are narrow.", "Letters A to Z, all caps.",
                     "A crate, a wheel. A plain mark."):
            with self.subTest(text=text):
                found = precheck.set_text_findings({**others, "B": ident("B", "Tide", concept=text)})
                self.assertEqual(found, [], text)
        for text in ("Unlike set A, the mark is round.", "A's set is greener.", "The same wheel as in A.",
                     "Unlike A, it is round.", "Bolder than C.", "Sets A and C share the wheel.",
                     "A setindeki çark.", "A’daki çark."):
            with self.subTest(text=text):
                found = precheck.set_text_findings({**others, "B": ident("B", "Tide", concept=text)})
                self.assertEqual(self.ids(found), [("B", "text.other-set")], text)

    def test_a_set_name_counts_only_as_a_whole_word(self):
        found = precheck.set_text_findings({"A": ident("A", "Close"),
                                            "B": ident("B", "Tide", mechanism="A closed counter, enclosed forms.")})
        self.assertEqual(found, [])
        found = precheck.set_text_findings({"A": ident("A", "Close"),
                                            "B": ident("B", "Tide", mechanism="Wider than Close, and warmer.")})
        self.assertEqual(self.ids(found), [("B", "text.other-set")])

    def test_english_article_at_sentence_start_is_not_flagged(self):
        found = precheck.set_text_findings({
            "A": ident("A", "Harbor"), "B": ident("B", "Tide"),
            "C": ident("C", "Night Ride", mechanism="A hexagon carries the whole idea. A second line.")})
        self.assertEqual(found, [])

    def test_own_id_and_name_are_not_flagged(self):
        found = precheck.set_text_findings({
            "A": ident("A", "Harbor"),
            "B": ident("B", "Night Ride", mechanism="Night Ride keeps one stroke: in B every part is cool.",
                       concept="Set B, Night Ride, at night.")})
        self.assertEqual(found, [])

    def test_japanese_text_does_not_crash_and_is_not_flagged(self):
        found = precheck.set_text_findings({
            "A": ident("A", "港", lang="ja"),
            "B": ident("B", "潮", mechanism="一本の線がすべてを担う。", differs_by="より柔らかく、静かな方向。",
                       concept="波の上の六角形。", lang="ja")})
        self.assertEqual(found, [])

    def test_short_names_are_not_matched(self):
        found = precheck.set_text_findings({"A": ident("A", "Ox"),
                                            "B": ident("B", "Tide", mechanism="The box and the fox.")})
        self.assertEqual(found, [])

    def test_second_person_only_in_languages_with_a_list(self):
        found = precheck.set_text_findings({
            "A": ident("A", "Liman", differs_by="zaten kullandığınız sans yerine bir slab", lang="tr")})
        self.assertEqual([(f["set"], f["id"], f["severity"], f["component"]) for f in found],
                         [("A", "text.second-person", "warn", "cohesion")])
        found = precheck.set_text_findings({
            "A": ident("A", "Hafen", differs_by="statt der Sans, die Sie schon benutzen, eine Slab", lang="de")})
        self.assertEqual(found, [])
        found = precheck.set_text_findings({"A": ident("A", "Harbor", mechanism="Built for YOUR evening ride")})
        self.assertEqual(self.ids(found), [("A", "text.second-person")])
        found = precheck.set_text_findings({"A": ident("A", "Harbor", mechanism="A young yokel")})
        self.assertEqual(found, [])

    def test_second_person_list_can_be_given(self):
        found = precheck.set_text_findings({"A": ident("A", "Hafen", mechanism="Für Sie gebaut", lang="de")},
                                           second_person={"de": ["sie"]})
        self.assertEqual(self.ids(found), [("A", "text.second-person")])


def load_guide():
    with open(os.path.join(TEMPLATES, "schema-guide.json"), encoding="utf-8") as fh:
        return json.load(fh)


def resolves(data, path):
    """Whether a guide path names a key present in data. A `[]` segment names a list; when more segments follow,
    they are looked up in the list's first item."""
    node = data
    segs = path.split(".")
    for i, seg in enumerate(segs):
        is_list = seg.endswith("[]")
        key = seg[:-2] if is_list else seg
        if not isinstance(node, dict) or key not in node:
            return False
        node = node[key]
        if is_list:
            if not isinstance(node, list):
                return False
            if i < len(segs) - 1:
                if not node:
                    return False
                node = node[0]
    return True


class SchemaGuideTest(unittest.TestCase):
    KINDS = ("sets", "identity", "brief")

    def test_each_guide_fits_in_4096_bytes(self):
        for kind in self.KINDS:
            with self.subTest(kind=kind):
                self.assertLessEqual(len(precheck.schema_text(kind).encode()), 4096)

    def test_minimal_examples_pass_their_validators(self):
        import identitylib
        guide = load_guide()
        self.assertEqual(identitylib.sets_problems({"schema": identitylib.SETS_SCHEMA,
                                                    "sets": [guide["sets"]["minimal"]]}), [])
        self.assertEqual(identitylib.brief_problems(guide["brief"]["minimal"]), [])
        self.assertEqual(identitylib.identity_problems(guide["identity"]["minimal"], partial=True), [])

    def test_every_sets_path_exists_in_the_example_or_the_minimal_set(self):
        guide = load_guide()
        first = example_draft()["sets"][0]
        for path, *_ in guide["sets"]["fields"]:
            with self.subTest(path=path):
                self.assertTrue(resolves(first, path) or resolves(guide["sets"]["minimal"], path))

    def test_the_sets_guide_covers_every_key_of_the_example_set(self):
        paths = [f[0] for f in load_guide()["sets"]["fields"]]
        first = example_draft()["sets"][0]
        heads = {p.split(".")[0].removesuffix("[]") for p in paths}
        ident_keys = {p.split(".")[1].removesuffix("[]") for p in paths if p.startswith("identity.")}
        self.assertEqual(set(first) - heads, set())
        self.assertEqual(set(first["identity"]) - ident_keys, set())

    def test_schema_without_a_kind_prints_the_sets_guide(self):
        code, out = run_main("schema")
        self.assertEqual(code, 0)
        guide, _, last = out.strip().rpartition("\n")  # brand.main ends every command with its next: line
        self.assertEqual(last, "next: brand.py validate WORK")
        self.assertEqual(guide.strip(), precheck.schema_text("sets").strip())
        self.assertIn("minimal:", out)

    def test_schema_json_prints_the_kind_object(self):
        code, out = run_main("schema", "brief", "--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), load_guide()["brief"])

    def test_unknown_kind_exits_2(self):
        r = run_brand("schema", "nope")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertNotIn("Traceback", r.stderr)


if __name__ == "__main__":
    unittest.main()
