"""Unit tests for skills/brand-identity/scripts/draft_sync.py: sets.json + brief.json -> set records."""
import contextlib
import copy
import dataclasses
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "skills", "brand-identity", "scripts")
TEMPLATES = os.path.join(ROOT, "skills", "brand-identity", "templates")
FONTS = os.path.join(ROOT, "tests", "fixtures", "fonts")
OUTFIT = os.path.join(FONTS, "Outfit[wght].ttf")
sys.path.insert(0, SCRIPTS)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import draft_sync  # noqa: E402
import fake_components as fake  # noqa: E402
import identitylib  # noqa: E402
import logolib as L  # noqa: E402
from test_build_incremental import run_brand, write_draft  # noqa: E402

WORK = os.path.join(tempfile.gettempdir(), "draft-sync-test-no-such-work")  # no site/logo.svg here
PIPELINE_KEYS = ("schema", "brand", "components", "derived", "audit")


def sha_of(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def example_identity():
    with open(os.path.join(TEMPLATES, "identity.example.json"), encoding="utf-8") as fh:
        ident = json.load(fh)
    disp = ident["type"]["display"]
    disp.update({"family": "Outfit", "source": "user", "file": OUTFIT, "location": {"wght": 600}, "weights": [600]})
    return ident


def example_palette():
    with open(os.path.join(TEMPLATES, "palette.example.json"), encoding="utf-8") as fh:
        return json.load(fh)


def draft_identity(ident):
    """The part of an identity the model writes in sets.json (the pipeline's keys left out)."""
    return {k: copy.deepcopy(v) for k, v in ident.items() if k not in PIPELINE_KEYS}


DISC_WITH_HOLE = ('<svg viewBox="0 0 100 100"><circle id="disc" cx="50" cy="50" r="40" data-color="primary"/>'
                  '<circle id="hole" cx="50" cy="50" r="15" data-op="subtract"/></svg>')


class Work:
    """A temporary work folder: sets/A/identity.json from the example, sets.json with the given entries."""

    def __init__(self, test, entries, brief=None):
        self.path = tempfile.mkdtemp()
        test.addCleanup(shutil.rmtree, self.path, True)
        sdir = os.path.join(self.path, "sets", "A")
        os.makedirs(sdir)
        with open(os.path.join(sdir, "identity.json"), "w", encoding="utf-8") as fh:
            json.dump(example_identity(), fh)
        self.write("sets.json", {"schema": "brand-identity/sets@1", "sets": entries})
        if brief is not None:
            self.write("brief.json", brief)

    def write(self, name, data):
        with open(os.path.join(self.path, name), "w", encoding="utf-8") as fh:
            fh.write(data if isinstance(data, str) else json.dumps(data))


def entry(ident=None, **kw):
    return {"identity": draft_identity(ident or example_identity()), "palette": example_palette(), **kw}


class PaletteFor(unittest.TestCase):
    def test_logos_palette_has_the_extended_colours(self):
        # palette_build.extra reaches `logos` as it reaches `build`: a part in ext-1 failed the colour-role gate in
        # `logos` only, because the built palette lists extended colours in brand[] and never matched the draft
        import colorlib
        import palette_build
        partial = {"schema": colorlib.SCHEMA_ID, "name": "Rays", "brand": [
            {"id": "brand-1", "name": "Emerald", "hex": "#009d5c", "source": "chosen", "locked": True},
            {"id": "brand-2", "name": "Lagoon", "hex": "#82d6de", "source": "chosen", "locked": True}]}
        ident = {"palette_build": {"extra": ["#9ea3a0:Ray grey:logo detail"]}}
        with tempfile.TemporaryDirectory() as sd, contextlib.redirect_stderr(io.StringIO()):
            pal, err = draft_sync._palette_for(partial, sd, ident)    # no palette.json yet: built in memory
            self.assertIsNone(err)
            self.assertEqual(L.resolve_color(pal, "ext-1"), "#9ea3a0")
            built = palette_build.build_palette(None, partial=colorlib.validate_palette(
                json.loads(json.dumps(partial)), partial=True), extras=[palette_build.parse_extra(ident[
                    "palette_build"]["extra"][0])])
            built["modes"]["light"]["textMuted"] = "#000001"          # marks the file: reuse vs. rebuild
            with open(os.path.join(sd, "palette.json"), "w", encoding="utf-8") as fh:
                json.dump(built, fh)
            pal, _err = draft_sync._palette_for(partial, sd, ident)
            self.assertEqual(pal["modes"]["light"]["textMuted"], "#000001")
            ident["palette_build"]["extra"] = ["9EA3A0:Ray grey:logo detail"]   # same colour, other spelling
            pal, _err = draft_sync._palette_for(partial, sd, ident)
            self.assertEqual(pal["modes"]["light"]["textMuted"], "#000001")
            ident["palette_build"]["extra"] = ["#9ea3a0:Ray grey:logo detail"]
            ident["palette_build"]["extra"].append("#556b2f:Moss:charts")
            pal, _err = draft_sync._palette_for(partial, sd, ident)   # an extra the file lacks: built again
            self.assertNotEqual(pal["modes"]["light"]["textMuted"], "#000001")
            self.assertEqual(L.resolve_color(pal, "ext-2"), "#556b2f")

    def test_logos_reuse_the_built_palette_when_the_build_reordered_brand(self):
        # palette_build puts seed and accent first (a dark ground listed first moves back); `logos` must still use
        # palette.json instead of a second in-memory build with other neutrals
        import colorlib
        import palette_build
        partial = {"schema": colorlib.SCHEMA_ID, "name": "Close", "brand": [
            {"id": "brand-1", "name": "Whinstone", "hex": "#1c2421", "source": "chosen", "locked": True},
            {"id": "brand-2", "name": "Lichen", "hex": "#bccb5c", "source": "chosen", "locked": True}]}
        with contextlib.redirect_stderr(io.StringIO()):
            built = palette_build.build_palette(None, partial=colorlib.validate_palette(
                json.loads(json.dumps(partial)), partial=True), dark_bg="#1c2421")
        self.assertEqual(built["brand"][0]["hex"], "#bccb5c")
        with tempfile.TemporaryDirectory() as sd:
            with open(os.path.join(sd, "palette.json"), "w", encoding="utf-8") as fh:
                json.dump(built, fh)
            pal, err = draft_sync._palette_for(partial, sd, {"palette_build": {"dark_bg": "#1c2421"}})
        self.assertIsNone(err)
        self.assertEqual(pal["modes"], built["modes"])


class MergeIdentity(unittest.TestCase):
    def test_a_key_dropped_from_the_draft_leaves_the_identity(self):
        base = dict(example_identity(), card={"ground": "dark"}, palette_build={"accent": "#ff0000"})
        draft = {k: v for k, v in example_identity().items()
                 if k not in ("schema", "brand", "components", "derived", "audit", "card", "palette_build")}
        merged = draft_sync.merge_identity(base, draft, {}, WORK)
        self.assertNotIn("card", merged)
        self.assertNotIn("palette_build", merged)

    def test_pipeline_keys_survive(self):
        base = example_identity()
        base["components"]["logo"]["sha256"] = "abc"
        base["audit"] = {"schema": "brand-identity/audit@1", "findings": []}
        merged = draft_sync.merge_identity(base, {"set": base["set"]}, {}, WORK)
        self.assertEqual(merged["components"]["logo"]["sha256"], "abc")
        self.assertEqual(merged["audit"], base["audit"])
        self.assertEqual(merged["palette"], "palette.json")

    def test_brief_source_and_mode_apply_before_validation(self):
        base = example_identity()
        base["components"]["type"] = {"mode": "refresh", "status": "proposed", "source": None, "sha256": None}
        brief = {"components": {"type": "refresh", "palette": "keep"}, "sources": {"type": "/f.ttf", "palette": "p.json"}}
        c = draft_sync.merge_identity(base, {}, brief, WORK)["components"]
        self.assertEqual(c["type"]["source"], "/f.ttf")
        self.assertEqual(c["palette"], {"mode": "keep", "status": "fixed", "source": "p.json", "sha256": None})

    def test_an_unchanged_component_keeps_its_status_and_hash(self):
        base = example_identity()
        base["components"]["logo"] = {"mode": "keep", "status": "fixed", "source": "l.svg", "sha256": "abc"}
        brief = {"components": {"logo": "keep"}, "sources": {"logo": "l.svg"}}
        self.assertEqual(draft_sync.merge_identity(base, {}, brief, WORK)["components"]["logo"]["sha256"], "abc")

    def test_a_set_without_a_folder_starts_from_the_brief(self):
        brief = {"brand": "Ferrow", "languages": ["en"], "components": {"palette": "keep"}, "sources": {"palette": "p.json"}}
        m = draft_sync.merge_identity(None, {"set": {"id": "C"}}, brief, WORK)
        self.assertEqual(m["brand"]["name"], "Ferrow")
        self.assertEqual(m["components"]["palette"]["status"], "fixed")
        self.assertEqual(m["components"]["logo"], {"mode": "new", "status": "proposed", "source": None, "sha256": None})


class ComponentStates(unittest.TestCase):
    """The brief is the full authority for the mode and source of every component it names."""

    def test_source_removed_from_brief_leaves_the_identity(self):
        old = {"type": identitylib.component_entry("refresh", "source/a.woff2")}
        brief = {"components": {"type": "refresh"}, "sources": {}}
        self.assertIsNone(draft_sync.component_states(brief, old, WORK)["type"]["source"])

    def test_site_logo_is_the_source_when_the_brief_names_none(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        os.makedirs(os.path.join(tmp, "site"))
        with open(os.path.join(tmp, "site", "logo.svg"), "w", encoding="utf-8") as fh:
            fh.write(DISC_WITH_HOLE)
        states = draft_sync.component_states({"components": {"logo": "keep"}}, {}, tmp)
        self.assertEqual(states["logo"]["source"], "site/logo.svg")
        # init --force on a folder whose identity already took the site logo: no change line, the source stays
        cache = os.path.join(tmp, "xdg-cache")
        os.makedirs(cache)
        env = {**os.environ, "XDG_CACHE_HOME": cache}
        r = run_brand("init", "Ferrow", "--sets", "1", "--langs", "en", "--state", "logo=keep", env=env, cwd=tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        work = os.path.join(tmp, "brand-identity", "ferrow")
        shutil.copytree(os.path.join(tmp, "site"), os.path.join(work, "site"))
        ip = os.path.join(work, "sets", "A", "identity.json")
        with open(ip, encoding="utf-8") as fh:
            ident = json.load(fh)
        ident["components"]["logo"] = identitylib.component_entry("keep", "site/logo.svg")  # as a build saves it
        with open(ip, "w", encoding="utf-8") as fh:
            json.dump(ident, fh)
        r = run_brand("init", "Ferrow", "--sets", "1", "--langs", "en", "--force", env=env, cwd=tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("logo source", r.stdout)
        write_draft(work, {"schema": "brand-identity/sets@1", "sets": [entry()]})
        recs = draft_sync.sync(work, write=False)
        self.assertEqual(recs[0]["identity"]["components"]["logo"]["source"], "site/logo.svg")

    def test_site_logo_is_the_source_of_a_kept_logo_when_the_brief_has_no_components(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        os.makedirs(os.path.join(tmp, "site"))
        with open(os.path.join(tmp, "site", "logo.svg"), "w", encoding="utf-8") as fh:
            fh.write(DISC_WITH_HOLE)
        old = {"logo": identitylib.component_entry("keep", None)}
        brief = {"schema": "brand-identity/brief@1", "brand": "Ferrow", "languages": ["en"]}  # v1.0: no components
        self.assertEqual(draft_sync.component_states(brief, old, tmp)["logo"]["source"], "site/logo.svg")

    def test_brief_without_the_component_keeps_the_old_entry(self):
        old = {"type": {"mode": "refresh", "status": "proposed", "source": "source/a.woff2", "sha256": "abc"}}
        brief = {"schema": "brand-identity/brief@1", "brand": "Ferrow", "languages": ["en"]}  # v1.0: no components
        self.assertEqual(draft_sync.component_states(brief, old, WORK)["type"], old["type"])

    def test_unchanged_entry_keeps_status_and_sha256(self):
        old = {"logo": {"mode": "keep", "status": "fixed", "source": "l.svg", "sha256": "abc"}}
        brief = {"components": {"logo": "keep"}, "sources": {"logo": "l.svg"}}
        self.assertEqual(draft_sync.component_states(brief, old, WORK)["logo"], old["logo"])


class Sync(unittest.TestCase):
    def test_misuse_svgs_that_is_not_an_object_is_one_error(self):
        for bad in ([], ["<svg/>"], "<svg/>"):
            with self.subTest(misuse_svgs=bad):
                work = Work(self, [entry(misuse_svgs=bad)])
                errors = draft_sync.sync(work.path, write=False)[0]["errors"]
                self.assertEqual(len([e for e in errors if "misuse_svgs" in e]), 1, errors)

    def test_an_invalid_brief_brand_field_is_one_error(self):
        brief = {"schema": "brand-identity/brief@1", "brand": "Ferrow", "languages": "en"}
        work = Work(self, [entry()], brief=brief)
        errors = draft_sync.sync(work.path, write=False)[0]["errors"]
        self.assertEqual([e for e in errors if "languages" in e],
                         ["brief: languages: non-empty list of language codes, e.g. [\"en\", \"tr\"]"])
        self.assertFalse([e for e in errors if e.startswith("identity: ")], errors)

    def test_sync_writes_symbols_only(self):
        with tempfile.TemporaryDirectory() as work:
            sdir = os.path.join(work, "sets", "A")
            os.makedirs(sdir)
            ident = example_identity()
            ip = os.path.join(sdir, "identity.json")
            with open(ip, "w", encoding="utf-8") as fh:
                json.dump(ident, fh)
            before = sha_of(ip)
            draft_ident = draft_identity(ident)
            draft_ident["set"]["name"] = "Changed in the draft"
            draft = {"schema": "brand-identity/sets@1",
                     "sets": [{"identity": draft_ident, "palette": example_palette(),
                               "symbol_svg": DISC_WITH_HOLE, "symbol_small_svg": None,
                               "wordmark_detail_svg": '<svg><rect id="cut" width="5" height="5"/></svg>'}]}
            with open(os.path.join(work, "sets.json"), "w", encoding="utf-8") as fh:
                json.dump(draft, fh)
            recs = draft_sync.sync(work, write=False)
            self.assertFalse(os.path.exists(os.path.join(sdir, "logo", "symbol.svg")))
            recs = draft_sync.sync(work)
            self.assertEqual(recs[0]["identity"]["set"]["name"], "Changed in the draft")
            self.assertEqual(recs[0]["identity"]["brand"], ident["brand"])
            self.assertTrue(os.path.isfile(os.path.join(sdir, "logo", "symbol.svg")))
            self.assertEqual(sha_of(ip), before)
            self.assertFalse(os.path.exists(os.path.join(sdir, "palette.json")))
            self.assertEqual(draft_sync.sync(work)[0]["written"], [])  # unchanged -> not rewritten
            detail = os.path.join(sdir, "logo", "wordmark-detail.svg")
            self.assertTrue(os.path.isfile(detail))
            draft["sets"][0]["wordmark_detail_svg"] = None
            with open(os.path.join(work, "sets.json"), "w", encoding="utf-8") as fh:
                json.dump(draft, fh)
            draft_sync.sync(work)
            self.assertFalse(os.path.exists(detail))                  # dropped from the draft -> dropped

    def test_every_identity_problem_is_one_error(self):
        ident = example_identity()
        ident["axes"]["warm_cool"] = 5
        del ident["type"]["display"]["license"]
        work = Work(self, [entry(ident)])
        recs = draft_sync.sync(work.path, write=False)
        self.assertEqual([e for e in recs[0]["errors"] if e.startswith("identity: ")],
                         ["identity: axes.warm_cool: integer -2..+2",
                          "identity: type.display.license: required (e.g. OFL-1.1, ITF-FFL-2.0, commercial)"])

    def test_a_broken_brief_is_reported_not_raised(self):
        work = Work(self, [entry()], brief="{")
        recs = draft_sync.sync(work.path, write=False)
        self.assertTrue(recs and all(any(e.startswith("brief: ") for e in r["errors"]) for r in recs))

    def test_an_unknown_brief_component_is_reported(self):
        work = Work(self, [entry()], brief={"components": {"icon": "new"}})
        recs = draft_sync.sync(work.path, write=False)
        self.assertTrue(any(e.startswith("brief: components.icon") for e in recs[0]["errors"]))

    def test_duplicate_set_ids_make_one_record_and_say_so(self):
        work = Work(self, [entry(), entry()])
        recs = draft_sync.sync(work.path, write=False)
        self.assertEqual([r["id"] for r in recs], ["A"])
        self.assertTrue(any("sets[1].identity.set.id" in e for e in recs[0]["errors"]))

    def test_a_sync_hook_that_raises_is_one_error_and_the_set_is_still_synced(self):
        def sync(entry, rec, write):
            raise RuntimeError("boom")
        work = Work(self, [entry(symbol_svg=DISC_WITH_HOLE)]).path
        with fake.registered(dataclasses.replace(fake.SWATCHBOOK, sync=sync)):
            recs = draft_sync.sync(work)
        self.assertIn("swatchbook: boom", recs[0]["errors"])
        self.assertTrue(os.path.isfile(os.path.join(recs[0]["set_dir"], "logo", "symbol.svg")))

    def test_draft_errors(self):
        work = Work(self, [entry()])
        os.remove(os.path.join(work.path, "sets.json"))
        with self.assertRaises(draft_sync.DraftError):
            draft_sync.sync(work.path, write=False)
        work.write("sets.json", "{")
        with self.assertRaises(draft_sync.DraftError):
            draft_sync.sync(work.path, write=False)
        work.write("sets.json", {"schema": "brand-identity/sets@2", "sets": [{}]})
        with self.assertRaises(draft_sync.DraftError) as cm:
            draft_sync.sync(work.path, write=False)
        self.assertIn("update the skill", str(cm.exception))
        work.write("sets.json", {"schema": "brand-identity/sets@1", "sets": []})
        with self.assertRaises(draft_sync.DraftError):
            draft_sync.sync(work.path, write=False)


def tree(root):
    """Every path under root, relative, with the file contents' hash (None for a folder)."""
    out = {}
    for d, dirs, files in os.walk(root):
        for name in dirs:
            out[os.path.relpath(os.path.join(d, name), root)] = None
        for name in files:
            out[os.path.relpath(os.path.join(d, name), root)] = sha_of(os.path.join(d, name))
    return out


class SetIds(unittest.TestCase):
    """An explicit set id must be one capital letter: the draft cannot be mapped onto set folders otherwise."""

    def work_in_a_parent(self, entries):
        """(parent, work): a Work moved one level down, so what lands beside it can be seen."""
        parent = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, parent, True)
        work = os.path.join(parent, "work")
        shutil.copytree(Work(self, entries).path, work)
        return parent, work

    def test_an_id_that_is_not_one_capital_letter_is_a_draft_error(self):
        for bad in ("../../x", "", "aa", "a", 2, []):
            with self.subTest(id=bad):
                ident = example_identity()
                ident["set"]["id"] = bad
                b = example_identity()
                b["set"]["id"] = "B"
                parent, work = self.work_in_a_parent([entry(symbol_svg=DISC_WITH_HOLE),
                                                      entry(b, symbol_svg=DISC_WITH_HOLE),
                                                      entry(ident, symbol_svg=DISC_WITH_HOLE)])
                before = tree(parent)
                with self.assertRaises(draft_sync.DraftError) as cm:
                    draft_sync.read_draft(work)
                self.assertIn(f"sets[2].identity.set.id: one capital letter A-Z, got {bad!r}", str(cm.exception))
                with self.assertRaises(draft_sync.DraftError):
                    draft_sync.sync(work)
                self.assertEqual(tree(parent), before)

    def test_an_entry_without_an_id_gets_its_letter_by_position(self):
        b = example_identity()
        del b["set"]["id"]
        work = Work(self, [entry(), entry(b)])
        self.assertEqual([r["id"] for r in draft_sync.sync(work.path, write=False)], ["A", "B"])

if __name__ == "__main__":
    unittest.main()
