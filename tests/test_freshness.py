"""Card freshness: identity_card.inputs_sha changes with every real input of the card and with nothing else (no
browser; a copy of templates/demo with fixture fonts, typelib switched off).
"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

TESTS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TESTS)
import test_card_board_kit as cbk  # noqa: E402  (puts the scripts folder on sys.path)

import identity_card  # noqa: E402
import identitylib  # noqa: E402
import pipeline  # noqa: E402
import presentlib as pl  # noqa: E402
import test_build_incremental as tbi  # noqa: E402

FONTS = os.path.join(os.path.dirname(TESTS), "tests", "fixtures", "fonts")


class CardHash(unittest.TestCase):
    def setUp(self):
        cbk._offline()
        self.addCleanup(cbk._restore)
        self.tmp = tempfile.mkdtemp(prefix="bi-fresh-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        xdg = os.path.join(self.tmp, "xdg-cache")
        os.makedirs(xdg)
        patcher = mock.patch.dict(os.environ, {"XDG_CACHE_HOME": xdg})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.work = cbk._copy_demo(self.tmp)
        self.a = os.path.join(self.work, "sets", "A")

    def sha(self, set_dir=None):
        return identity_card.inputs_sha(set_dir or self.a)

    def test_card_hash_ignores_date_and_card_findings(self):
        def audit(findings):
            return lambda d: d.__setitem__("audit", {"schema": identitylib.AUDIT_SCHEMA, "passed": True,
                                                     "counts": {}, "findings": findings})
        path = os.path.join(self.a, "identity.json")
        cbk._edit(path, audit([]))  # an audited set (the card shows whether there is an audit at all)
        first = self.sha()
        with mock.patch.object(pl, "today", lambda d=None, t=None: "31 DEC 2099"):  # the card's date source
            self.assertEqual(first, self.sha())
        cbk._edit(path, audit([identitylib.finding("content-clamped", "card", "warn", "text clamped")]))
        self.assertEqual(first, self.sha())

    def test_card_hash_tracks_inputs(self):
        """Each change on its own clean copy of the demo work folder."""
        for name in ("palette", "logo_svg", "i18n", "font_bytes", "set_count", "kept_png_logo"):
            with self.subTest(name):
                self.work = cbk._copy_demo(tempfile.mkdtemp(dir=self.tmp))
                self.a = os.path.join(self.work, "sets", "A")
                set_dir, mutate = getattr(self, f"_{name}")()
                before = self.sha(set_dir)
                mutate()
                self.assertNotEqual(before, self.sha(set_dir))

    def _palette(self):
        return self.a, lambda: cbk._edit(os.path.join(self.a, "palette.json"),
                                         lambda d: d["modes"]["light"].__setitem__("primary", "#123456"))

    def _logo_svg(self):
        path = os.path.join(self.a, "logo", "build", "horizontal.svg")  # the primary logo (no master-*.svg)

        def mutate():
            with open(path, encoding="utf-8") as fh:
                svg = fh.read()
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(svg.replace("<circle ", '<circle fill="#ff0000" ', 1))
        return self.a, mutate

    def _i18n(self):
        # <work>/i18n.json is read only for a document language the skill does not ship (en.json always wins
        # for English), so the brand's document language here is one without a shipped catalogue
        cbk._edit(os.path.join(self.a, "identity.json"), lambda d: d["brand"].__setitem__("doc_lang", "nl"))

        def mutate():
            with open(os.path.join(self.work, "i18n.json"), "w", encoding="utf-8") as fh:
                json.dump({"_lang": "nl", "card.title": "X"}, fh)
        return self.a, mutate

    def _font_bytes(self):
        font = os.path.join(self.work, "fonts", "Arvo-copy.ttf")  # static: the card uses this very file
        os.makedirs(os.path.dirname(font))
        shutil.copy(os.path.join(FONTS, "Arvo-Regular.ttf"), font)
        cbk._edit(os.path.join(self.a, "identity.json"), lambda d: d["type"]["text"].__setitem__("file", font))

        def mutate():
            with open(font, "ab") as fh:
                fh.write(b"\0")
        return self.a, mutate

    def _set_count(self):
        def mutate():
            os.makedirs(os.path.join(self.work, "sets", "D"))
            shutil.copy(os.path.join(self.work, "sets", "C", "identity.json"),
                        os.path.join(self.work, "sets", "D", "identity.json"))
        return self.a, mutate

    def _kept_png_logo(self):
        c = os.path.join(self.work, "sets", "C")
        shutil.rmtree(os.path.join(c, "logo"))
        png = os.path.join(self.work, "brand", "logo.png")
        os.makedirs(os.path.dirname(png))
        with open(png, "wb") as fh:
            fh.write(b"\x89PNG\r\n\x1a\n" + b"\0" * 16)
        cbk._edit(os.path.join(c, "identity.json"), lambda d: d["components"].__setitem__(
            "logo", {"mode": "keep", "status": "fixed", "source": "brand/logo.png", "sha256": None}))

        def mutate():
            with open(png, "ab") as fh:
                fh.write(b"\1")
        return c, mutate

    def test_identity_argument_replaces_the_one_on_disk(self):
        ident = pl.load_set(self.a)["identity"]
        ident["set"]["name"] = "Another Name"
        self.assertNotEqual(self.sha(), identity_card.inputs_sha(self.a, ident))


class ToolFingerprint(unittest.TestCase):
    """freshness.tool_fingerprint on a fake skill folder: the bundled data the build reads counts, the library not."""

    def setUp(self):
        import freshness
        self.fr = freshness
        self.skill = tempfile.mkdtemp(prefix="bi-fingerprint-")
        self.addCleanup(shutil.rmtree, self.skill, True)
        for rel in ("scripts/a.py", "assets/languages.json.gz", "assets/fonts/catalog.json",
                    "assets/fonts/gf-latin-core.txt", "assets/library/x.json"):
            path = os.path.join(self.skill, *rel.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("v1")
        self.addCleanup(freshness.tool_fingerprint.cache_clear)

    def fingerprint(self):
        self.fr.tool_fingerprint.cache_clear()
        with mock.patch.object(self.fr, "SKILL", self.skill):
            return self.fr.tool_fingerprint()

    def test_bundled_data_counts_library_does_not(self):
        for rel, counts in (("assets/languages.json.gz", True), ("assets/fonts/catalog.json", True),
                            ("assets/fonts/gf-latin-core.txt", True), ("assets/library/x.json", False)):
            with self.subTest(rel):
                before = self.fingerprint()
                with open(os.path.join(self.skill, *rel.split("/")), "a", encoding="utf-8") as fh:
                    fh.write("+")
                self.assertEqual(counts, before != self.fingerprint())

    def test_installed_dependency_versions_count(self):
        installed = {"fonttools": "4.50.0", "uharfbuzz": "0.40.0", "skia-pathops": "0.8.0"}
        with mock.patch.object(self.fr, "_dependency_version", side_effect=lambda n: installed[n]):
            before = self.fingerprint()
            self.assertEqual(before, self.fingerprint())
            for name, new in (("fonttools", "4.51.0"), ("uharfbuzz", "0.41.0"), ("skia-pathops", "missing")):
                with self.subTest(name):
                    old = installed[name]
                    installed[name] = new
                    self.assertNotEqual(before, self.fingerprint())
                    installed[name] = old
        self.assertEqual(set(self.fr.DEPENDENCIES), set(installed))

    def test_missing_dependency_is_recorded_as_missing(self):
        self.assertEqual(self.fr._dependency_version("no-such-package-bi-test"), "missing")


@unittest.skipUnless(tbi.HAS_BROWSER, "no Chromium-based browser")
class SetHash(unittest.TestCase):
    """pipeline.set_inputs_sha on a work folder where one bench-draft set was built."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="bi-sethash-")
        cls.work, cls.env, draft = tbi.make_work(cls.tmp, 1)
        r = tbi.run_brand("build", cls.work, "--json", env=cls.env)
        if r.returncode != 0:
            raise RuntimeError(f"build failed: {r.stdout} {r.stderr}")
        cls.entry = draft["sets"][0]
        with open(os.path.join(cls.work, "brief.json"), encoding="utf-8") as fh:
            cls.brief = json.load(fh)
        cls.a = os.path.join(cls.work, "sets", "A")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def sha(self, entry=None, brief=None):
        with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": self.env["XDG_CACHE_HOME"]}):
            return pipeline.set_inputs_sha(self.work, self.a, entry or self.entry, brief or self.brief)

    def test_set_hash_tracks_entry_brief_and_outputs(self):
        first = self.sha()
        self.assertEqual(first, self.sha())
        entry = json.loads(json.dumps(self.entry))
        entry["identity"]["set"]["mechanism"] = "another mechanism"
        self.assertNotEqual(first, self.sha(entry=entry))
        brief = dict(self.brief, tagline="Another tagline")
        self.assertNotEqual(first, self.sha(brief=brief))
        pal = os.path.join(self.a, "palette.json")
        with open(pal, encoding="utf-8") as fh:
            orig = fh.read()
        cbk._edit(pal, lambda d: d["modes"]["light"].__setitem__("primary", "#123456"))
        self.assertNotEqual(first, self.sha())
        with open(pal, "w", encoding="utf-8") as fh:
            fh.write(orig)
        self.assertEqual(first, self.sha())
        svg = next(n for n in sorted(os.listdir(os.path.join(self.a, "logo", "build"))) if n.endswith(".svg"))
        os.remove(os.path.join(self.a, "logo", "build", svg))
        self.assertNotEqual(first, self.sha())


class SetHashFiles(unittest.TestCase):
    """pipeline.set_inputs_sha without a build: the user's own font file and an unreadable identity."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bi-sethash-files-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.set_dir = os.path.join(self.tmp, "sets", "A")
        os.makedirs(self.set_dir)
        self.entry, self.brief = {"identity": {}}, {"brand": "X"}

    def sha(self):
        return pipeline.set_inputs_sha(self.tmp, self.set_dir, self.entry, self.brief)

    def test_user_font_file_bytes_count(self):
        font = os.path.join(self.tmp, "Brand-VF.ttf")
        shutil.copyfile(os.path.join(cbk.ROOT, "tests", "fixtures", "fonts", "Outfit[wght].ttf"), font)
        with open(os.path.join(self.set_dir, "identity.json"), "w", encoding="utf-8") as fh:
            json.dump({"type": {"display": {"family": "Brand", "file": font}}}, fh)
        first = self.sha()
        self.assertEqual(first, self.sha())
        with open(font, "ab") as fh:
            fh.write(b"\0")
        self.assertNotEqual(first, self.sha())

    def test_user_font_siblings_count(self):
        """font_audit reads same-folder font files (weight count) and licence texts next to a user font."""
        folder = os.path.join(self.tmp, "brand-fonts")
        os.makedirs(folder)
        font = os.path.join(folder, "Brand-VF.ttf")
        shutil.copyfile(os.path.join(cbk.ROOT, "tests", "fixtures", "fonts", "Outfit[wght].ttf"), font)
        with open(os.path.join(self.set_dir, "identity.json"), "w", encoding="utf-8") as fh:
            json.dump({"type": {"display": {"family": "Brand", "file": font}}}, fh)
        for name, counts in (("notes.txt", False), ("Brand-Bold.otf", True), ("OFL.txt", True)):
            with self.subTest(name):
                before = self.sha()
                with open(os.path.join(folder, name), "w", encoding="utf-8") as fh:
                    fh.write("x")
                named = self.sha()
                self.assertEqual(counts, before != named)
                with open(os.path.join(folder, name), "a", encoding="utf-8") as fh:
                    fh.write("y")  # the bytes count too, not only the name
                self.assertEqual(counts, named != self.sha())

    def test_unreadable_identity_is_never_equal(self):
        self.assertNotEqual(self.sha(), self.sha())


if __name__ == "__main__":
    unittest.main()
