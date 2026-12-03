"""Unit tests for skills/brand-identity/scripts/typelib.py. Network tests run only with BI_NETWORK_TESTS=1."""
import os
import shutil
import ssl
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "skills", "brand-identity", "scripts")
FIXTURES = os.path.join(ROOT, "tests", "fixtures", "fonts")
ARVO = os.path.join(FIXTURES, "Arvo-Regular.ttf")
OUTFIT = os.path.join(FIXTURES, "Outfit[wght].ttf")
sys.dont_write_bytecode = True
sys.path.insert(0, SCRIPTS)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import typelib as tl  # noqa: E402
from tls_server import _TlsServer, needs_openssl  # noqa: E402
from fontTools.ttLib import TTFont  # noqa: E402

NETWORK = os.environ.get("BI_NETWORK_TESTS") == "1"


def no_wght_font(dest_dir):
    """Outfit with its wght axis renamed to XROT: a variable font that has no wght axis (like Tilt Neon)."""
    font = TTFont(OUTFIT)
    for axis in font["fvar"].axes:
        if axis.axisTag == "wght":
            axis.axisTag = "XROT"
    for inst in font["fvar"].instances:
        if "wght" in inst.coordinates:
            inst.coordinates["XROT"] = inst.coordinates.pop("wght")
    for table in ("STAT", "avar", "HVAR", "MVAR"):
        if table in font:
            del font[table]
    out = os.path.join(dest_dir, "NoWght[XROT].ttf")
    font.save(out)
    return out


def overlap_vf(dest_dir, cjk=True):
    """Variable font whose simple glyphs are two overlapping rectangles; uni4E00 is mapped to U+4E00 when cjk.
    Aacute (U+00C1) is a composite of A and the unencoded acutecomb."""
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen
    from fontTools.ttLib.tables.TupleVariation import TupleVariation
    from fontTools.ttLib.tables._g_l_y_f import Glyph, GlyphComponent

    def two_boxes():
        pen = TTGlyphPen(None)
        for x0, y0, x1, y1 in ((100, 0, 400, 600), (300, 200, 600, 800)):
            pen.moveTo((x0, y0))
            pen.lineTo((x0, y1))
            pen.lineTo((x1, y1))
            pen.lineTo((x1, y0))
            pen.closePath()
        return pen.glyph()

    def composite(*parts):
        glyph = Glyph()
        glyph.numberOfContours = -1
        glyph.components = []
        for name, dy in parts:
            comp = GlyphComponent()
            comp.glyphName, comp.x, comp.y, comp.flags = name, 0, dy, 0x4  # ROUND_XY_TO_GRID
            glyph.components.append(comp)
        return glyph

    names = [".notdef", "A", "uni4E00", "acutecomb"]
    fb = FontBuilder(1000, isTTF=True)
    fb.setupGlyphOrder(names + ["Aacute"])
    fb.setupCharacterMap({0x41: "A", (0x4E00 if cjk else 0x42): "uni4E00", 0xC1: "Aacute"})
    glyphs = {n: two_boxes() for n in names}
    glyphs["Aacute"] = composite(("A", 0), ("acutecomb", 900))
    fb.setupGlyf(glyphs)
    fb.setupHorizontalMetrics({n: (700, 100) for n in names + ["Aacute"]})
    fb.setupHorizontalHeader(ascent=800, descent=-200)
    fb.setupNameTable({"familyName": "Ovl", "styleName": "Regular"})
    fb.setupOS2()
    fb.setupPost()
    fb.setupFvar([("wght", 100, 400, 900, "Weight")], [])
    shift = [(10, 0)] * 4 + [(0, 0)] * 4 + [(0, 0)] * 4  # first contour x+10; 4 phantom points
    fb.setupGvar({n: [TupleVariation({"wght": (0, 1, 1)}, list(shift))] for n in names})
    out = os.path.join(dest_dir, "Ovl[wght].ttf" if cjk else "OvlLatin[wght].ttf")
    fb.save(out)
    return out


class TempCache(unittest.TestCase):
    """Every test gets its own XDG cache so nothing touches ~/.cache."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bi-typelib-")
        self.env = mock.patch.dict(os.environ, {"XDG_CACHE_HOME": self.tmp})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)


class TestLanguages(unittest.TestCase):
    def test_default_script(self):
        cases = {"tr": "tr_Latn", "tr-TR": "tr_Latn", "en": "en_Latn", "de": "de_Latn", "az": "az_Latn",
                 "sr": "sr_Cyrl", "sr-Latn": "sr_Latn", "zh": "zh_Hans", "zh-Hant": "zh_Hant", "ar": "ar_Arab",
                 "ja": "ja_Jpan", "pa": "pa_Guru", "tr_Latn": "tr_Latn", "pt-BR": "pt_Latn"}
        for code, want in cases.items():
            self.assertEqual(tl.lang_id(code), want, code)

    def test_unknown_language(self):
        with self.assertRaises(ValueError):
            tl.lang_id("qqq")
        with self.assertRaises(ValueError):
            tl.lang_id("")

    def test_bcp47(self):
        self.assertEqual(tl.bcp47("tr"), "tr")
        self.assertEqual(tl.bcp47("tr_Latn"), "tr")
        self.assertEqual(tl.bcp47("sr_Latn"), "sr-Latn")
        self.assertEqual(tl.bcp47("sr"), "sr")


class TestCasing(unittest.TestCase):
    def test_turkish(self):
        self.assertEqual(tl.case_text("istanbul ılık", "upper", "tr"), "İSTANBUL ILIK")
        self.assertEqual(tl.case_text("İSTANBUL ILIK", "lower", "tr"), "istanbul ılık")
        self.assertEqual(tl.case_text("bilgi", "upper", "az"), "BİLGİ")
        self.assertEqual(tl.case_text("bilgi", "upper", "tr-TR"), "BİLGİ")

    def test_other_languages(self):
        self.assertEqual(tl.case_text("editorial", "upper", "en"), "EDITORIAL")
        self.assertEqual(tl.case_text("İSTANBUL", "lower", "en"), "i̇stanbul")  # no Turkish rule outside tr/az
        self.assertEqual(tl.case_text("straße", "upper", "de"), "STRASSE")
        self.assertEqual(tl.case_text("Moonvault", "as-is", "tr"), "Moonvault")
        with self.assertRaises(ValueError):
            tl.case_text("x", "title", "en")


class TestTextproto(unittest.TestCase):
    SAMPLE = '''# comment
name: "Demo Sans"
designer: "A, B"
license: "OFL"
category: "SANS_SERIF"
fonts {
  name: "Demo Sans"
  style: "normal"
  weight: 400
  filename: "DemoSans[wght].ttf"
  copyright: "Copyright \\"Demo\\" " "Authors"
}
fonts {
  style: "italic"
  weight: 400
  filename: "DemoSans-Italic[wght].ttf"
}
subsets: "latin"
subsets: "menu"
axes {
  tag: "wght"
  min_value: 100.0
  max_value: 900.0
}
'''

    def test_parse(self):
        pb = tl.parse_textproto(self.SAMPLE)
        self.assertEqual(pb["name"], ["Demo Sans"])
        self.assertEqual(len(pb["fonts"]), 2)
        self.assertEqual(pb["fonts"][0]["weight"], [400])
        self.assertEqual(pb["fonts"][0]["copyright"], ['Copyright "Demo" Authors'])
        self.assertEqual(pb["axes"][0]["min_value"], [100.0])
        meta = tl._family_meta(pb, "ofl/demosans")
        self.assertEqual(meta["license"], "OFL-1.1")
        self.assertEqual(meta["subsets"], ["latin"])
        self.assertEqual(meta["axes"], {"wght": [100.0, 900.0]})
        self.assertEqual(tl._pick_file(meta, {}), "DemoSans[wght].ttf")
        self.assertEqual(tl._pick_file(meta, {"ital": 1}), "DemoSans-Italic[wght].ttf")

    def test_static_pick_closest_weight(self):
        meta = {"family": "X", "fonts": [{"filename": f"X-{w}.ttf", "style": "normal", "weight": w}
                                         for w in (300, 400, 700)]}
        self.assertEqual(tl._pick_file(meta, {"wght": 650}), "X-700.ttf")
        self.assertEqual(tl._pick_file(meta, {}), "X-400.ttf")


class TestFontInfo(unittest.TestCase):
    def test_static(self):
        info = tl.font_info(ARVO)
        self.assertFalse(info["variable"])
        self.assertEqual(info["names"]["family"], "Arvo")
        self.assertAlmostEqual(info["metrics"]["x_over_cap"], 0.683, places=2)
        self.assertGreater(info["cmap_size"], 100)
        self.assertFalse(info["tnum"])

    def test_variable(self):
        info = tl.font_info(OUTFIT)
        self.assertTrue(info["variable"])
        self.assertEqual([(a["tag"], a["min"], a["max"]) for a in info["axes"]], [("wght", 100.0, 900.0)])
        self.assertIn("kern", info["features"])

    def test_tabular_figures(self):
        self.assertEqual(tl.tabular_figures(TTFont(OUTFIT)), "tnum")
        self.assertIsNone(tl.tabular_figures(TTFont(ARVO)))
        self.assertEqual(tl.font_info(OUTFIT)["tabular"], "tnum")

    def test_tabular_by_default(self):
        f = TTFont(ARVO)
        cmap, hmtx = f.getBestCmap(), f["hmtx"]
        for d in "0123456789":
            g = cmap[ord(d)]
            hmtx[g] = (1200, hmtx[g][1])  # monospaced-style figures
        self.assertEqual(tl.tabular_figures(f), "default")

    def test_tnum_that_leaves_digits_unequal_does_not_count(self):
        f = TTFont(OUTFIT)
        lk = tl._feature_lookups(f["GSUB"].table, "tnum")
        mapping = next(st.mapping for l in lk for st in tl._subtables(l) if getattr(st, "mapping", None))
        nine = mapping[f.getBestCmap()[ord("9")]]
        adv, lsb = f["hmtx"][nine]
        f["hmtx"][nine] = (adv + 5, lsb)   # 5/1000 em off: a defect that does not show
        self.assertEqual(tl.tabular_figures(f), "tnum-approx")
        f["hmtx"][nine] = (adv + 10, lsb)  # exactly 1% of the em: still tabular
        self.assertEqual(tl.tabular_figures(f), "tnum-approx")
        f["hmtx"][nine] = (adv + 11, lsb)  # beyond 1%
        self.assertIsNone(tl.tabular_figures(f))

    def test_not_a_font(self):
        with tempfile.NamedTemporaryFile(suffix=".ttf") as fh:
            fh.write(b"not a font")
            fh.flush()
            with self.assertRaises(tl.FontError):
                tl.font_info(fh.name)


class TestResolveFont(TempCache):
    def test_variable_file_is_instanced_with_every_axis_pinned(self):
        p = tl.resolve_font("Outfit", {"wght": 600}, file=OUTFIT)
        self.assertTrue(str(p).startswith(self.tmp), p)
        f = TTFont(str(p))
        for table in ("fvar", "gvar", "HVAR", "avar"):
            self.assertNotIn(table, f)
        self.assertEqual(f["OS/2"].usWeightClass, 600)
        # overlaps removed: no glyph keeps the OVERLAP_SIMPLE flag
        glyf = f["glyf"]
        for name in ("A", "B", "o"):
            g = glyf[name]
            if g.isComposite() or not g.numberOfContours:
                continue
            self.assertFalse(any(flag & 0x40 for flag in g.flags), name)

    def test_cache_reused(self):
        p1 = tl.resolve_font("Outfit", {"wght": 500}, file=OUTFIT)
        mtime = os.stat(p1).st_mtime_ns
        p2 = tl.resolve_font("Outfit", {"wght": 500}, file=OUTFIT)
        self.assertEqual(p1, p2)
        self.assertEqual(os.stat(p2).st_mtime_ns, mtime)
        p3 = tl.resolve_font("Outfit", {"wght": 700}, file=OUTFIT)
        self.assertNotEqual(p1, p3)

    def test_missing_axes_pinned_at_default(self):
        p = tl.resolve_font("Outfit", None, file=OUTFIT)
        self.assertNotIn("fvar", TTFont(str(p)))

    def test_static_file_returned_as_is(self):
        self.assertEqual(tl.resolve_font("Arvo", {"wght": 400}, file=ARVO), Path(ARVO))

    def test_bad_locations(self):
        with self.assertRaisesRegex(tl.FontError, "wght 100..900"):
            tl.resolve_font("Outfit", {"opsz": 14}, file=OUTFIT)
        with self.assertRaisesRegex(tl.FontError, "outside"):
            tl.resolve_font("Outfit", {"wght": 1000}, file=OUTFIT)
        with self.assertRaisesRegex(tl.FontError, "not found"):
            tl.resolve_font("X", file=os.path.join(self.tmp, "missing.ttf"))

    def test_weight_on_a_font_without_wght_is_ignored(self):
        vf = no_wght_font(self.tmp)
        p = tl.resolve_font("NoWght", {"wght": 400}, file=vf)
        self.assertNotIn("fvar", TTFont(str(p)))
        self.assertEqual(p, tl.resolve_font("NoWght", {}, file=vf))  # same instance: wght did not count

    def test_other_unknown_axes_still_fail_on_a_font_without_wght(self):
        with self.assertRaisesRegex(tl.FontError, "XROT 100..900"):
            tl.resolve_font("NoWght", {"opsz": 14}, file=no_wght_font(self.tmp))

    def test_cjk_glyphs_keep_overlaps_latin_glyphs_lose_them(self):
        f = TTFont(str(tl.resolve_font("Ovl", {"wght": 600}, file=overlap_vf(self.tmp))))
        a, han = f["glyf"]["A"], f["glyf"]["uni4E00"]
        self.assertEqual(a.numberOfContours, 1)
        self.assertFalse(any(fl & 0x40 for fl in a.flags))
        self.assertEqual(han.numberOfContours, 2)
        self.assertTrue(han.flags[0] & 0x40)

    def test_component_of_a_latin_composite_loses_its_overlap_in_a_cjk_font(self):
        f = TTFont(str(tl.resolve_font("Ovl", {"wght": 600}, file=overlap_vf(self.tmp))))
        acute = f["glyf"]["acutecomb"]  # unencoded: reached only through Aacute's components
        self.assertEqual(acute.numberOfContours, 1)
        self.assertFalse(any(fl & 0x40 for fl in acute.flags))

    def test_font_without_cjk_removes_every_overlap(self):
        f = TTFont(str(tl.resolve_font("Ovl", {"wght": 600}, file=overlap_vf(self.tmp, cjk=False))))
        self.assertEqual([f["glyf"][g].numberOfContours for g in ("A", "uni4E00")], [1, 1])

    def test_sources_that_are_not_downloaded(self):
        for src in ("fontshare", "commercial", "user"):
            with self.assertRaisesRegex(tl.FontError, "file="):
                tl.resolve_font("General Sans", {"wght": 500}, source=src)
        with self.assertRaises(tl.FontError):
            tl.resolve_font("X", source="adobe")

    def test_google_family_from_cache_without_network(self):
        d = Path(self.tmp) / "brand-identity" / "fonts" / "google" / "ofl" / "outfit"
        d.mkdir(parents=True)
        shutil.copy(OUTFIT, d / "Outfit[wght].ttf")
        (d / "METADATA.pb").write_text('name: "Outfit"\nlicense: "OFL"\ncategory: "SANS_SERIF"\n'
                                       'fonts {\n  name: "Outfit"\n  style: "normal"\n  weight: 400\n'
                                       '  filename: "Outfit[wght].ttf"\n}\nsubsets: "latin"\n'
                                       'axes {\n  tag: "wght"\n  min_value: 100.0\n  max_value: 900.0\n}\n',
                                       encoding="utf-8")
        with mock.patch.object(tl, "_fetch", side_effect=AssertionError("network used")):
            p = tl.resolve_font("Outfit", {"wght": 700})
        self.assertEqual(TTFont(str(p))["OS/2"].usWeightClass, 700)

    def test_unknown_google_family(self):
        err = tl.FontError("x: HTTP 404 from y")
        with mock.patch.object(tl, "_fetch", side_effect=err):
            with self.assertRaisesRegex(tl.FontError, "not a Google Fonts family"):
                tl.resolve_font("Definitely Not A Font Family")


class TestHttpsContext(unittest.TestCase):
    """https_context(): SSL_CERT_FILE is read in Python, so a CA file under a non-ASCII path works on Windows, where
    OpenSSL reads the variable through the ANSI code page."""
    PEM = "-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----\n"

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bi-ssl-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.dir = os.path.join(self.tmp, "Çalışma Klasörü ş")
        os.makedirs(self.dir)
        self.cert = os.path.join(self.dir, "cert.pem")

    @staticmethod
    def _loads_of(load, text):
        """The recorded load_verify_locations calls that loaded `text`. On Windows create_default_context() loads the
        system store through the same method, once per certificate, so only the test file's own load is counted."""
        return [c for c in load.call_args_list if c.kwargs.get("cadata") == text]

    def test_ca_file_under_a_non_ascii_path_is_loaded_as_cadata(self):
        with open(self.cert, "w", encoding="ascii") as fh:
            fh.write(self.PEM)
        with mock.patch.dict(os.environ, {"SSL_CERT_FILE": self.cert}), \
                mock.patch.object(ssl.SSLContext, "load_verify_locations") as load:
            ctx = tl.https_context()
        self.assertIsInstance(ctx, ssl.SSLContext)
        self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(ctx.check_hostname)
        self.assertEqual(len(self._loads_of(load, self.PEM)), 1)

    def test_no_ca_file_or_a_missing_one_loads_nothing_extra(self):
        with open(self.cert, "w", encoding="ascii") as fh:
            fh.write(self.PEM)  # present but not named by SSL_CERT_FILE: never loaded
        for env in ({}, {"SSL_CERT_FILE": os.path.join(self.dir, "missing.pem")}):
            with self.subTest(env=env):
                clean = {k: v for k, v in os.environ.items() if k != "SSL_CERT_FILE"}
                with mock.patch.dict(os.environ, dict(clean, **env), clear=True), \
                        mock.patch.object(ssl.SSLContext, "load_verify_locations") as load:
                    ctx = tl.https_context()
                self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
                self.assertEqual(self._loads_of(load, self.PEM), [])

    def test_ca_file_without_certificates_is_ignored_like_openssl_does(self):
        with open(self.cert, "w", encoding="ascii") as fh:
            fh.write("not a certificate\n")
        with mock.patch.dict(os.environ, {"SSL_CERT_FILE": self.cert}):
            ctx = tl.https_context()
        self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)

    @needs_openssl
    def test_real_certificate_under_a_non_ascii_path_is_trusted(self):
        tls = _TlsServer(None)
        try:
            shutil.copy(os.path.join(tls.dir, "cert.pem"), self.cert)
        finally:
            tls.close()
        with mock.patch.dict(os.environ, {"SSL_CERT_FILE": self.cert}):
            ctx = tl.https_context()
        subjects = [dict(x[0] for x in c["subject"]) for c in ctx.get_ca_certs()]
        self.assertIn({"commonName": "127.0.0.1"}, subjects)

    def test_font_fetch_uses_the_context(self):
        ctx = object()
        resp = mock.MagicMock()
        resp.__enter__.return_value.read.return_value = b"data"
        with mock.patch.object(tl, "https_context", return_value=ctx), \
                mock.patch("urllib.request.urlopen", return_value=resp) as urlopen:
            self.assertEqual(tl._fetch("https://fonts.test/a.ttf", "font"), b"data")
        self.assertIs(urlopen.call_args.kwargs["context"], ctx)


@unittest.skipUnless(NETWORK, "network test (BI_NETWORK_TESTS=1)")
class TestNetwork(TempCache):
    def test_fraunces_every_axis_pinned(self):
        p = tl.resolve_font("Fraunces", {"wght": 600, "opsz": 144})
        f = TTFont(str(p))
        self.assertNotIn("fvar", f)
        self.assertEqual(f["OS/2"].usWeightClass, 600)
        meta = tl.google_family("Fraunces")
        self.assertEqual(meta["license"], "OFL-1.1")
        self.assertIn("SOFT", meta["axes"])

    def test_static_google_family(self):
        p = tl.resolve_font("Arvo", {"wght": 700})
        self.assertEqual(TTFont(str(p))["OS/2"].usWeightClass, 700)


if __name__ == "__main__":
    unittest.main()
