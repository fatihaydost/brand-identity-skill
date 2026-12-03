"""Unit tests for skills/brand-identity/scripts/identitylib.py and `brand.py init` (stdlib unittest)."""
import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "skills", "brand-identity", "scripts")
EXAMPLE = os.path.join(ROOT, "skills", "brand-identity", "templates", "identity.example.json")
sys.path.insert(0, SCRIPTS)

import identitylib as I  # noqa: E402


class IdentityContract(unittest.TestCase):
    def setUp(self):
        with open(EXAMPLE, encoding="utf-8") as fh:
            self.ok = json.load(fh)

    def broken(self, mutate):
        d = copy.deepcopy(self.ok)
        mutate(d)
        return d

    def assertRejects(self, mutate, field):
        with self.assertRaises(I.IdentityError) as cm:
            I.validate_identity(self.broken(mutate))
        self.assertIn(field, str(cm.exception))

    def test_example_is_valid(self):
        I.load_identity(EXAMPLE)

    def test_axis_out_of_range(self):
        self.assertRejects(lambda d: d["axes"].update(warm_cool=3), "axes.warm_cool")

    def test_unknown_axis(self):
        self.assertRejects(lambda d: d["axes"].update(spicy_mild=1), "axes.spicy_mild")

    def test_raw_hex_in_logo_colours(self):
        self.assertRejects(lambda d: d["logo"]["colors"].update(symbol="#112233"), "logo.colors.symbol")

    def test_keep_needs_fixed_and_source(self):
        self.assertRejects(lambda d: d["components"]["logo"].update(mode="keep"), "components.logo.status")
        self.assertRejects(lambda d: d["components"]["logo"].update(mode="keep", status="fixed"),
                           "components.logo.source")

    def test_symbol_logo_needs_svg(self):
        self.assertRejects(lambda d: d["logo"].update(symbol=None), "logo.symbol")

    def test_defaults_used_needs_reason(self):
        self.assertRejects(lambda d: d["defaults_used"].append({"id": "inter-body", "why": ""}),
                           "defaults_used[0].why")

    def test_face_license_required(self):
        self.assertRejects(lambda d: d["type"]["display"].pop("license"), "type.display.license")

    def test_save_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "identity.json")
            I.save_identity(p, self.ok)
            self.assertEqual(I.load_identity(p), self.ok)


class InitCommand(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.work = os.path.join(self.tmp, "brand-identity", "tomo")
        self.brief_path = os.path.join(self.work, "brief.json")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_init_makes_partial_sets(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "brand.py"), "init", "Moon Vault",
                                "--sets", "2", "--langs", "en,tr", "--state", "logo=keep"],
                               cwd=tmp, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            work = os.path.join(tmp, "brand-identity", "moon-vault")
            dirs = I.set_dirs(work)
            self.assertEqual([os.path.basename(d) for d in dirs], ["A", "B"])
            d = I.load_identity(os.path.join(dirs[0], "identity.json"), partial=True)
            self.assertEqual(d["components"]["logo"], {"mode": "keep", "status": "fixed", "source": None,
                                                       "sha256": None})
            self.assertEqual(d["brand"]["languages"], ["en", "tr"])

    def test_too_many_sets(self):
        r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "brand.py"), "init", "X", "--sets", "5"],
                           capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("--sets", r.stderr)

    # `init --force` over an existing work folder: set component modes follow the brief.

    def init(self, *argv):
        r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "brand.py"), "init", *argv],
                           cwd=self.tmp, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def path(self, sid):
        return os.path.join(self.work, "sets", sid, "identity.json")

    def load(self, sid):
        with open(self.path(sid), encoding="utf-8") as fh:
            return json.load(fh)

    def asset(self, name):
        p = os.path.join(self.tmp, name)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("x")
        return p

    def test_force_updates_component_modes_of_existing_sets(self):
        self.init("Tomo", "--sets", "2")
        r = self.init("Tomo", "--sets", "2", "--force", "--state", "logo=none")
        for sid in ("A", "B"):
            c = self.load(sid)["components"]
            self.assertEqual(c["logo"], {"mode": "none", "status": "not_applicable", "source": None, "sha256": None})
            self.assertEqual(c["type"]["mode"], "new")
        self.assertIn("set A: logo new -> none", r.stdout)
        self.assertIn("set B: logo new -> none", r.stdout)

    def test_force_keeps_states_that_were_not_named(self):
        logo_svg, font = self.asset("logo.svg"), self.asset("font.ttf")
        self.init("Tomo", "--sets", "2", "--state", "logo=keep", "--source", f"logo={logo_svg}")
        a = self.load("A")
        a["components"]["logo"]["sha256"] = "abc"
        I.save_identity(self.path("A"), a, partial=True)
        r = self.init("Tomo", "--sets", "2", "--force", "--state", "type=refresh", "--source", f"type={font}")
        with open(self.brief_path, encoding="utf-8") as fh:
            brief = json.load(fh)
        self.assertEqual(brief["components"], {"logo": "keep", "type": "refresh", "palette": "new"})
        self.assertEqual(brief["sources"], {"logo": logo_svg, "type": font})
        c = self.load("A")["components"]
        self.assertEqual((c["logo"]["mode"], c["logo"]["sha256"]), ("keep", "abc"))
        self.assertEqual(c["type"], {"mode": "refresh", "status": "proposed", "source": font, "sha256": None})
        self.assertIn("set A: type new -> refresh", r.stdout)
        a_lines = [ln for ln in r.stdout.splitlines() if ln.startswith("set A:")]
        self.assertNotIn("logo", "".join(a_lines))

    def test_first_init_uses_the_defaults(self):
        r = self.init("Tomo", "--sets", "1", "--force")
        self.assertEqual({c: v["mode"] for c, v in self.load("A")["components"].items()},
                         {"logo": "new", "type": "new", "palette": "new"})
        self.assertNotIn(" -> ", r.stdout)

    def test_force_reaches_sets_beyond_the_sets_count(self):
        self.init("Tomo", "--sets", "1")
        d = self.load("A")
        d["set"]["id"] = "D"
        os.makedirs(os.path.dirname(self.path("D")))
        I.save_identity(self.path("D"), d, partial=True)
        r = self.init("Tomo", "--sets", "2", "--force", "--state", "logo=none")
        self.assertEqual(self.load("D")["components"]["logo"]["mode"], "none")
        self.assertIn("set D: logo new -> none", r.stdout)

    def test_force_grows_new_sets_from_the_merged_brief(self):
        self.init("Tomo", "--sets", "1", "--state", "logo=keep")
        self.init("Tomo", "--sets", "2", "--force")
        self.assertEqual(self.load("B")["components"]["logo"]["mode"], "keep")

    def test_force_warns_and_leaves_non_object_identity_untouched(self):
        self.init("Tomo", "--sets", "2")
        with open(self.path("A"), "w", encoding="utf-8") as fh:
            fh.write("[]")
        r = self.init("Tomo", "--sets", "2", "--force", "--state", "logo=none")
        a_lines = [ln for ln in r.stdout.splitlines() if ln.startswith("set A:")]
        self.assertEqual(len(a_lines), 1, r.stdout)
        self.assertIn("warn:", a_lines[0])
        with open(self.path("A"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "[]")
        self.assertEqual(self.load("B")["components"]["logo"]["mode"], "none")


class CheckCommand(unittest.TestCase):
    @unittest.skipUnless(hasattr(os, "symlink") and os.name != "nt", "needs symlinks")
    def test_requirements_found_through_a_symlinked_skill(self):
        """~/.claude/skills/brand-identity -> repo/skills/brand-identity must still point at the repo's requirements."""
        tmp = tempfile.mkdtemp()
        try:
            link = os.path.join(tmp, "skills", "brand-identity")
            os.makedirs(os.path.dirname(link))
            os.symlink(os.path.join(ROOT, "skills", "brand-identity"), link)
            code = ("import sys; sys.argv=['brand.py']; import runpy; "
                    f"g = runpy.run_path({os.path.join(link, 'scripts', 'brand.py')!r}, run_name='probe'); "
                    "print(g['_requirements']())")
            r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, stdin=subprocess.DEVNULL)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(os.path.realpath(r.stdout.strip()), os.path.realpath(os.path.join(ROOT, "requirements.txt")))
        finally:
            import shutil
            shutil.rmtree(tmp)


import identitylib  # noqa: E402  (same module as I; the name the contract tests below use)


def example():
    with open(EXAMPLE, encoding="utf-8") as fh:
        return json.load(fh)


def put(d, path, value):
    """put(d, "logo.colors", []) sets d["logo"]["colors"] = []."""
    keys = path.split(".")
    for k in keys[:-1]:
        d = d[k]
    d[keys[-1]] = value


MALFORMED = [("brand", []), ("set", "A"), ("axes", []), ("components", {"logo": "new"}),
             ("components.logo.mode", []), ("type", "Inter"), ("type.display", "Inter"),
             ("type.display.weights", "400"), ("type.display.location", []), ("logo", []),
             ("logo.colors", []), ("logo.clear_space", "x"), ("logo.min_size", 5), ("logo.wordmark", "x"),
             ("logo.lockups", "horizontal"), ("logo.misuse", {}), ("palette_build", []), ("card", "dark"),
             ("audit", []), ("defaults_used", {}), ("rationale", "x"), ("derived", [1])]


class MultiError(unittest.TestCase):
    def broken(self):
        d = example()
        d["axes"]["warm_cool"] = 5
        del d["type"]["display"]["license"]
        d["logo"]["colors"]["symbol"] = "#ff0000"
        d["defaults_used"] = [{"id": "x"}]
        return d

    def test_every_problem_is_listed_in_document_order(self):
        self.assertEqual([p.path for p in identitylib.identity_problems(self.broken())],
                         ["axes.warm_cool", "type.display.license", "logo.colors.symbol", "defaults_used[0].why"])

    def test_validate_raises_once_with_all_of_them(self):
        with self.assertRaises(identitylib.IdentityError) as cm:
            identitylib.validate_identity(self.broken())
        self.assertEqual(len(cm.exception.problems), 4)
        self.assertEqual(str(cm.exception).count("\n"), 3)

    def test_a_broken_section_is_one_problem_and_the_rest_is_still_checked(self):
        d = example()
        d["type"] = "Inter"
        d["rationale"] = [{"claim": "c", "evidence": "vibes"}]
        self.assertEqual([p.path for p in identitylib.identity_problems(d)], ["type", "rationale[0].evidence"])

    def test_no_json_value_makes_it_raise(self):
        self.assertEqual([p.path for p in identitylib.identity_problems([])], ["identity"])
        for path, value in MALFORMED:
            with self.subTest(path=path):
                d = example()
                put(d, path, value)
                self.assertTrue(identitylib.identity_problems(d))

    def test_valid_example_has_no_problems(self):
        self.assertEqual(identitylib.identity_problems(example()), [])

    def test_load_identity_lists_them_under_the_file_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "identity.json")
            with open(p, "w", encoding="utf-8") as fh:
                json.dump(self.broken(), fh)
            with self.assertRaises(identitylib.IdentityError) as cm:
                identitylib.load_identity(p)
        lines = str(cm.exception).splitlines()
        self.assertTrue(lines[0].endswith("4 contract problems"), lines[0])
        self.assertEqual(len(lines), 5)
        for line in lines[1:]:
            self.assertTrue(line.startswith("  "), line)
        self.assertEqual(len(cm.exception.problems), 4)


V1_BRIEF = {"schema": "brand-identity/brief@1", "brand": "Ferrow", "tagline": "", "site": None, "languages": ["en"],
            "doc_lang": "en", "numbers": True, "components": {"logo": "new", "type": "new", "palette": "new"},
            "sources": {}, "sets": 3, "sector": "", "audience": "", "attributes": [], "competitors": [], "axes": [],
            "copy": {"sentence": "", "nav": [], "cta": ""}}     # what v1.0.0-v1.1.1 `init` wrote


class EvidenceList(unittest.TestCase):
    def test_popular_unsupported_is_valid_in_an_identity(self):
        d = example()
        d["rationale"] = [{"claim": "c", "evidence": "popular-unsupported"}]
        self.assertEqual(identitylib.identity_problems(d), [])


class BriefContract(unittest.TestCase):
    def test_a_published_brief_is_valid(self):
        self.assertEqual(identitylib.brief_problems(V1_BRIEF), [])
        self.assertEqual(identitylib.brief_problems({"schema": V1_BRIEF["schema"], "brand": "Ferrow"}), [])

    def test_every_problem_is_listed(self):
        b = dict(V1_BRIEF, languages="en", sets=9, components={"logo": "maybe", "icon": "new"}, sources={"type": ""})
        self.assertEqual([p.path for p in identitylib.brief_problems(b)],
                         ["languages", "components.logo", "components.icon", "sources.type", "sets"])

    def test_not_an_object(self):
        self.assertEqual([p.path for p in identitylib.brief_problems("x")], ["brief"])

    def test_every_sentence_form_init_writes_is_valid(self):
        import contextlib
        import io
        import brand
        forms = {"none": [], "plain": ["--sentence", "Plain text"],
                 "per-language": ["--sentence", "en=Text", "--sentence", "tr=Metin"],
                 "plain + per-language": ["--sentence", "Plain text", "--sentence", "tr=Metin"]}
        for form, args in forms.items():
            with self.subTest(form=form), tempfile.TemporaryDirectory() as tmp:
                with contextlib.redirect_stdout(io.StringIO()):
                    rc = brand.main(["init", "Ferrow", "--sets", "1", "--langs", "en,tr", "--root", tmp, *args])
                self.assertEqual(rc, 0)
                with open(os.path.join(tmp, "ferrow", "brief.json"), encoding="utf-8") as fh:
                    brief = json.load(fh)
                self.assertEqual(identitylib.brief_problems(brief), [], brief.get("copy"))

    def test_sentence_values_must_be_strings(self):
        b = dict(V1_BRIEF, copy={"sentence": {"*": "Plain", "tr": 3}})
        self.assertEqual([p.path for p in identitylib.brief_problems(b)], ["copy.sentence"])

    def test_each_field_is_checked(self):
        cases = {"doc_lang": "english language", "numbers": "yes", "site": 3, "attributes": "warm",
                 "sources": ["logo.svg"]}
        for key, value in cases.items():
            with self.subTest(key=key):
                self.assertEqual([p.path for p in identitylib.brief_problems(dict(V1_BRIEF, **{key: value}))], [key])
        for key, value in (("nav", "Menu"), ("cta", ["Book"])):
            with self.subTest(key=f"copy.{key}"):
                b = dict(V1_BRIEF, copy=dict(V1_BRIEF["copy"], **{key: value}))
                self.assertEqual([p.path for p in identitylib.brief_problems(b)], [f"copy.{key}"])


class SetsContract(unittest.TestCase):
    def draft(self, *ids):
        return {"schema": "brand-identity/sets@1",
                "sets": [{"identity": {"set": {"id": i}}, "palette": None, "symbol_svg": None} for i in ids]}

    def test_set_id_of(self):
        self.assertEqual(identitylib.set_id_of({"identity": {"set": {"id": "C"}}}, 0), "C")
        self.assertEqual(identitylib.set_id_of({"identity": {}}, 1), "B")
        self.assertEqual(identitylib.set_id_of(None, 2), "C")

    def test_duplicate_and_bad_ids(self):
        self.assertEqual([p.path for p in identitylib.sets_problems(self.draft("A", "A", "aa"))],
                         ["sets[0].identity.set.id", "sets[1].identity.set.id", "sets[2].identity.set.id"])

    def test_shape(self):
        d = self.draft("A")
        d["sets"][0].update(palette="x", symbol_svg=3, misuse_svgs=[])
        self.assertEqual([p.path for p in identitylib.sets_problems(d)],
                         ["sets[0].palette", "sets[0].symbol_svg", "sets[0].misuse_svgs"])
        self.assertEqual([p.path for p in identitylib.sets_problems({"schema": d["schema"], "sets": []})], ["sets"])


class Upcast(unittest.TestCase):
    def test_current_schema_is_returned_as_is(self):
        d = example()
        self.assertIs(identitylib.upcast("identity", d), d)

    def test_a_registered_step_runs_in_memory_and_the_file_is_not_rewritten(self):
        step = lambda d: dict(d, schema=identitylib.SCHEMA)  # noqa: E731
        old = example()
        old["schema"] = "brand-identity/identity@0"
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "identity.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(old, fh)
            with open(path, "rb") as fh:
                before = fh.read()
            with mock.patch.dict(identitylib.UPCASTS, {("identity", "brand-identity/identity@0"): step}):
                self.assertEqual(identitylib.load_identity(path)["schema"], identitylib.SCHEMA)
            with open(path, "rb") as fh:
                self.assertEqual(fh.read(), before)

    def test_pre_release_and_newer_formats_say_what_to_do(self):
        with self.assertRaisesRegex(identitylib.IdentityError, "brand-color"):
            identitylib.upcast("palette", {"schema": "brand-color/palette@1"})
        with self.assertRaisesRegex(identitylib.IdentityError, "update the skill"):
            identitylib.upcast("sets", {"schema": "brand-identity/sets@2"})

    def test_non_objects_pass_through(self):
        self.assertEqual(identitylib.upcast("brief", []), [])

    def test_a_non_string_schema_is_left_to_the_validator(self):
        d = {"schema": []}
        self.assertIs(identitylib.upcast("identity", d), d)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "identity.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump({"schema": []}, fh)
            with self.assertRaises(identitylib.IdentityError) as cm:
                identitylib.load_identity(path)
        self.assertIn("schema", [p.path for p in cm.exception.problems])


if __name__ == "__main__":
    unittest.main()
