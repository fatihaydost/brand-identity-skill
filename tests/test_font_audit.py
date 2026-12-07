"""Unit tests for skills/brand-identity/scripts/font_audit.py. Network tests run only with BI_NETWORK_TESTS=1."""
import contextlib
import io
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "skills", "brand-identity", "scripts")
FIXTURES = os.path.join(ROOT, "tests", "fixtures", "fonts")
ARVO = os.path.join(FIXTURES, "Arvo-Regular.ttf")
OUTFIT = os.path.join(FIXTURES, "Outfit[wght].ttf")
BRAND = os.path.join(SCRIPTS, "brand.py")
sys.dont_write_bytecode = True
sys.path.insert(0, SCRIPTS)
import font_audit as fa  # noqa: E402
import identitylib  # noqa: E402
import typelib  # noqa: E402
from fontTools.ttLib import TTFont  # noqa: E402

NETWORK = os.environ.get("BI_NETWORK_TESTS") == "1"
KEYS = {"id", "component", "severity", "measured", "threshold", "message", "suggested_fix"}


def by_id(findings):
    return {f["id"]: f for f in findings}


class TempCache(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bi-fontaudit-")
        self.env = mock.patch.dict(os.environ, {"XDG_CACHE_HOME": self.tmp})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)


class TestArvo(TempCache):
    """Arvo (static, one weight) lacks Ğ ğ İ Ş ş: the Turkish coverage gate must fail."""

    def test_turkish_coverage_gate(self):
        fs = fa.audit(ARVO, ["tr"])
        f = by_id(fs)["type.coverage.tr_Latn"]
        self.assertEqual(f["severity"], "gate")
        for ch in "Ğ ğ İ Ş ş".split():
            self.assertIn(ch, f["message"])
        self.assertEqual(f["threshold"], "100% base exemplars")
        self.assertTrue(f["measured"].endswith("/58"), f["measured"])

    def test_english_passes_coverage(self):
        ids = by_id(fa.audit(ARVO, ["en"]))
        self.assertNotIn("type.coverage.en_Latn", ids)
        self.assertEqual(ids["type.coverage.gf-latin-core"]["severity"], "info")

    def test_licence_from_sibling_ofl_text(self):
        self.assertNotIn("type.license", by_id(fa.audit(ARVO, ["en"])))

    def test_licence_unknown_is_a_gate(self):
        d = os.path.join(self.tmp, "lonely")
        os.makedirs(d)
        shutil.copy(ARVO, d)
        f = by_id(fa.audit(os.path.join(d, "Arvo-Regular.ttf"), ["en"]))["type.license"]
        self.assertEqual(f["severity"], "gate")

    def test_declared_commercial_licence_is_a_note(self):
        f = by_id(fa.audit(ARVO, ["en"], license="commercial"))["type.license"]
        self.assertEqual(f["severity"], "info")
        self.assertIn("Commercial", f["message"])

    def test_declared_licence_mismatch_warns(self):
        ids = by_id(fa.audit(ARVO, ["en"], license="Apache-2.0"))
        f = ids["type.license-mismatch"]
        self.assertEqual((f["severity"], f["measured"], f["threshold"]), ("warn", "OFL-1.1", "Apache-2.0"))
        for same in ("OFL", "SIL OFL 1.1", "ofl-1.1"):
            ids = by_id(fa.audit(ARVO, ["en"], license=same))
            self.assertNotIn("type.license-mismatch", ids, same)
            self.assertNotIn("type.license", ids, same)  # canonicalised: no commercial note for "OFL"

    def test_tnum_gate_only_with_numbers(self):
        self.assertNotIn("type.tnum", by_id(fa.audit(ARVO, ["en"])))
        self.assertEqual(by_id(fa.audit(ARVO, ["en"], numbers=True))["type.tnum"]["severity"], "gate")

    def test_tabular_by_default_passes_numbers_gate(self):
        f = TTFont(ARVO)
        cmap, hmtx = f.getBestCmap(), f["hmtx"]
        for d in "0123456789":
            hmtx[cmap[ord(d)]] = (1200, hmtx[cmap[ord(d)]][1])
        d = os.path.join(self.tmp, "mono")
        os.makedirs(d)
        f.save(os.path.join(d, "ArvoTab.ttf"))
        shutil.copy(os.path.join(FIXTURES, "OFL-Arvo.txt"), d)
        self.assertNotIn("type.tnum", by_id(fa.audit(os.path.join(d, "ArvoTab.ttf"), ["en"], numbers=True)))

    def test_single_weight_warns_for_text_only(self):
        self.assertEqual(by_id(fa.audit(ARVO, ["en"]))["type.weights"]["severity"], "warn")
        self.assertNotIn("type.weights", by_id(fa.audit(ARVO, ["en"], role="display")))

    def test_finding_shape(self):
        for f in fa.audit(ARVO, ["en", "tr"], numbers=True):
            self.assertTrue(KEYS <= set(f), f)
            self.assertEqual(f["component"], "type")
            self.assertIn(f["severity"], identitylib.SEVERITIES)
            json.dumps(f)

    def test_bad_arguments(self):
        with self.assertRaises(ValueError):
            fa.audit(ARVO, ["en"], uses=("print-on-mars",))
        with self.assertRaises(ValueError):
            fa.audit(ARVO, ["qqq"])


class TestOutfit(TempCache):
    def test_no_gates_en_tr_numbers(self):
        fs = fa.audit(OUTFIT, ["en", "tr"], numbers=True, uses=("web", "logo", "app", "pdf"))
        gates = [f["id"] for f in fs if f["severity"] == "gate"]
        self.assertEqual(gates, [])
        ids = by_id(fs)
        self.assertNotIn("type.weights", ids)  # wght 100-900 spans 400-700
        self.assertIn("type.web-weight", ids)

    def test_confusables_consistent_with_threshold(self):
        f = TTFont(OUTFIT)
        iou = fa.confusable_iou(f, {"wght": 400})
        self.assertEqual(set(iou), {"I/l", "I/1", "l/1"})
        self.assertTrue(all(0 <= v <= 1 for v in iou.values()))
        flagged = "type.confusables" in by_id(fa.audit(OUTFIT, ["en"]))
        self.assertEqual(flagged, max(iou.values()) > fa.IOU_WARN)

    def test_confusables_severity_by_role(self):
        with mock.patch.object(fa, "IOU_WARN", 0.1):  # force the finding whatever the measured value
            self.assertEqual(by_id(fa.audit(OUTFIT, ["en"], role="text"))["type.confusables"]["severity"], "warn")
            self.assertEqual(by_id(fa.audit(OUTFIT, ["en"], role="display"))["type.confusables"]["severity"],
                             "info")

    def test_extended_coverage_is_info(self):
        for f in fa.audit(OUTFIT, ["en", "tr"]):
            if f["id"].endswith(".extended"):
                self.assertEqual(f["severity"], "info")

    def test_optional_capital_sharp_s_is_a_warning(self):
        cov = fa.coverage(TTFont(ARVO).getBestCmap(), "de_Latn")
        self.assertEqual(cov["base"], [])
        self.assertEqual(cov["optional"], ["\u1E9E"])
        ids = by_id(fa.audit(ARVO, ["de"]))
        self.assertNotIn("type.coverage.de_Latn", ids)
        self.assertEqual(ids["type.coverage.de_Latn.optional"]["severity"], "warn")

    def test_identical_glyphs_iou_is_one(self):
        f = TTFont(OUTFIT)
        self.assertEqual(fa.confusable_iou(f, {"wght": 400}, pairs=(("l", "l"),))["l/l"], 1.0)

    def test_low_contrast_sans(self):
        self.assertGreater(fa.stroke_contrast(TTFont(OUTFIT), {"wght": 400}), 0.8)

    def test_coverage_helper(self):
        cmap = TTFont(ARVO).getBestCmap()
        cov = fa.coverage(cmap, "tr_Latn")
        self.assertEqual(sorted(cov["base"]), sorted("Ğ İ Ş ğ ş".split()))
        self.assertEqual(fa._tokens("a {ch} ◌̂ é"), ["a", "ch", "é"])


def _raises(fn, *args):
    """The exception `fn(*args)` raised, or None."""
    try:
        fn(*args)
    except Exception as e:  # noqa: BLE001 - returned to the caller
        return e
    return None


class TestWoff2Timeout(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bi-woff2-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_large_font_timeout_stops_the_estimate(self):
        level = logging.getLogger("fontTools.subset").level
        with mock.patch.object(fa, "WOFF2_INPROCESS_GLYPHS", 0):
            t0 = time.time()
            with self.assertRaises(TimeoutError):
                fa.woff2_kb(OUTFIT, fa.LATIN, timeout=0.01)
            out = {}
            th = threading.Thread(target=lambda: out.setdefault("e", _raises(fa.woff2_kb, OUTFIT, fa.LATIN, 0.01)))
            th.start()
            th.join()  # not the main thread: a signal timer would not work here
            self.assertIsInstance(out["e"], TimeoutError)
            self.assertLess(time.time() - t0, 2.0)
        # Regression guards: no estimate thread left behind, parent loggers untouched by the child path.
        self.assertNotIn("woff2-estimate", [t.name for t in threading.enumerate()])
        self.assertEqual(logging.getLogger("fontTools.subset").level, level)

    def test_child_and_in_process_estimates_agree(self):
        kb = fa.woff2_kb(OUTFIT, fa.LATIN)
        with mock.patch.object(fa, "WOFF2_INPROCESS_GLYPHS", 0):
            self.assertEqual(fa.woff2_kb(OUTFIT, fa.LATIN, timeout=60), kb)
        self.assertGreater(kb, 5)

    def test_estimate_does_not_depend_on_the_clock(self):
        # A save stamps head.modified with "now" unless told not to; the WOFF2 bytes, and so the rounded KB,
        # would then differ between two calls on the same input. fontTools reads "now" from SOURCE_DATE_EPOCH.
        from fontTools import subset
        saved = []
        for now in ("1600000000", "1900000123"):
            with mock.patch.dict(os.environ, {"SOURCE_DATE_EPOCH": now}), fa._quiet_fonttools():
                saved.append(fa._woff2_bytes(OUTFIT, fa.LATIN, subset, TTFont))
        self.assertEqual(saved[0], saved[1])
        self.assertEqual(fa._woff2_kb(OUTFIT, fa.LATIN, subset, TTFont), round(len(saved[0]) / 1024))

    def test_errors_propagate(self):
        bad = os.path.join(self.tmp, "bad.ttf")
        with open(bad, "wb") as fh:
            fh.write(b"not a font")
        level = logging.getLogger("fontTools.subset").level
        with self.assertRaises(Exception):
            fa.woff2_kb(bad, fa.LATIN)
        broken = os.path.join(self.tmp, "broken-gsub.ttf")  # maxp readable, subsetting fails in process
        with open(OUTFIT, "rb") as fh:
            data = bytearray(fh.read())
        with TTFont(OUTFIT, lazy=True) as font:
            entry = font.reader.tables["GSUB"]
        data[entry.offset:entry.offset + entry.length] = b"\xff" * entry.length
        with open(broken, "wb") as fh:
            fh.write(data)
        with self.assertRaises(Exception):
            fa.woff2_kb(broken, fa.LATIN)
        self.assertEqual(logging.getLogger("fontTools.subset").level, level)
        with mock.patch.object(fa, "WOFF2_INPROCESS_GLYPHS", 0), self.assertRaises(RuntimeError):
            fa.woff2_kb(bad, fa.LATIN, timeout=60)

    def test_child_error_with_a_non_ascii_path_under_a_non_utf8_locale(self):
        missing = os.path.join(self.tmp, "\u015eirket Yok.ttf")
        with mock.patch.dict(os.environ, {"PYTHONIOENCODING": "cp1254", "PYTHONUTF8": "0"}), \
                mock.patch.object(fa, "WOFF2_INPROCESS_GLYPHS", 0), self.assertRaises(RuntimeError):
            fa.woff2_kb(missing, fa.LATIN, timeout=60)

    def test_child_path_handles_a_non_ascii_file_name(self):
        copy = os.path.join(self.tmp, "\u015eirket Font.ttf")
        shutil.copy(OUTFIT, copy)
        with mock.patch.object(fa, "WOFF2_INPROCESS_GLYPHS", 0):
            self.assertGreater(fa.woff2_kb(copy, fa.LATIN, timeout=60), 5)

    def test_empty_child_stdout_raises_runtime_error(self):
        for out in ("", "  \n"):
            empty = subprocess.CompletedProcess(args=[], returncode=0, stdout=out, stderr="")
            with mock.patch.object(fa, "WOFF2_INPROCESS_GLYPHS", 0), \
                    mock.patch("subprocess.run", return_value=empty), \
                    self.assertRaises(RuntimeError):
                fa.woff2_kb(OUTFIT, fa.LATIN, timeout=60)

    def test_audit_reports_skipped_timeout(self):
        with mock.patch.object(fa, "woff2_kb", side_effect=TimeoutError("took longer than 20 s")):
            f = by_id(fa.audit(OUTFIT, ["en"]))["type.web-weight"]
        self.assertEqual(f["severity"], "info")
        self.assertIn("skipped: timeout", f["message"])


class TestCatalogueHelpers(unittest.TestCase):
    CAT = {"lang_index": ["en_Latn", "ja_Jpan", "tr_Latn"], "families": [
        {"family": "Alpha", "source": "google", "category": "sans-serif", "popularity": 3,
         "coverage": {"langs": "oA=="}, "features": {"tnum": True}},                       # bits 101: en, tr
        {"family": "Beta", "source": "google", "category": "serif", "popularity": 1,
         "coverage": {"langs": "gA=="}, "features": {"tnum": False}, "ai_default": True},   # bits 100: en only
        {"family": "Gamma JP", "source": "google", "category": "sans-serif", "popularity": 2, "measured": False,
         "subsets": ["japanese", "latin", "latin-ext"]},
        {"family": "Delta", "source": "fontshare", "license": "ITF-FFL-2.0", "render": False,
         "category": "sans-serif", "script": "latin"},
    ]}

    def test_families_covering(self):
        self.assertEqual(fa.families_covering("tr_Latn", self.CAT), ["Gamma JP", "Alpha"])
        self.assertEqual(fa.families_covering("ja_Jpan", self.CAT), ["Gamma JP"])
        self.assertIsNone(fa.families_covering("de_Latn", self.CAT))

    def test_search_filters(self):
        rows, _ = fa.search(langs=["tr"], catalog=self.CAT)
        self.assertEqual([r["family"] for r in rows], ["Gamma JP", "Alpha", "Delta"])
        rows, _ = fa.search(langs=["ja"], catalog=self.CAT)
        self.assertEqual([r["family"] for r in rows], ["Gamma JP"])
        rows, _ = fa.search(klass="serif", langs=["en"], catalog=self.CAT)
        self.assertEqual([r["family"] for r in rows], ["Beta"])
        rows, _ = fa.search(numbers=True, langs=["en"], catalog=self.CAT)
        self.assertEqual([r["family"] for r in rows], ["Alpha"])
        rows, _ = fa.search(exclude_defaults=True, langs=["en"], catalog=self.CAT)
        self.assertNotIn("Beta", [r["family"] for r in rows])
        rows, notes = fa.search(langs=["de"], catalog=self.CAT)
        self.assertEqual(len(rows), 4)
        self.assertTrue(any("not indexed" in n for n in notes))


class TestSearchRankingAndClasses(unittest.TestCase):
    CAT = {"lang_index": ["en_Latn"], "families": [
        {"family": n, "source": "google", "category": c, "popularity": p, "coverage": {"langs": "gA=="},
         "metrics": m, "features": {}, **({"stroke": st} if st else {})}
        for n, c, p, m, st in [
            ("Archivo", "sans-serif", 10, {"o_aspect": 0.89, "O_aspect": 0.96, "contrast": 0.81}, "sans"),
            ("Archivo Black", "sans-serif", 20, {"o_aspect": 0.9, "O_aspect": 0.9, "contrast": 0.8}, "sans"),
            ("Chivo Mono", "monospace", 40, {"o_aspect": 0.9, "O_aspect": 0.9}, None),
            ("Chivo", "sans-serif", 50, {"o_aspect": 0.89, "O_aspect": 0.81, "contrast": 0.68}, "sans"),
            ("Jost", "sans-serif", 30, {"o_aspect": 0.99, "O_aspect": 0.99, "contrast": 0.93}, "sans"),
            ("Bodoni Moda", "serif", 60, {"o_aspect": 0.95, "O_aspect": 0.83, "contrast": 0.15}, "serif"),
            ("Lora", "serif", 5, {"o_aspect": 0.95, "O_aspect": 0.96, "contrast": 0.37}, "serif"),
        ]]}

    def names(self, **kw):
        return [r["family"] for r in fa.search(catalog=self.CAT, langs=["en"], **kw)[0]]

    def test_exact_then_word_start_then_substring(self):
        self.assertEqual(self.names(query="Chivo"), ["Chivo", "Chivo Mono", "Archivo", "Archivo Black"])
        self.assertEqual(self.names(query="black")[0], "Archivo Black")

    def test_class_aliases(self):
        self.assertEqual(fa.class_def("grotesk")[0], "grotesque")
        self.assertEqual(fa.class_def("Neo Grotesk")[0], "neo-grotesque")
        self.assertEqual(fa.class_def("garalde")[0], "old-style")
        self.assertEqual(fa.class_def("script")[0], "handwriting")
        with self.assertRaisesRegex(ValueError, "geometric.*didone"):
            fa.class_def("blobby")

    def test_measured_proxy_when_tags_unavailable(self):
        with mock.patch.object(fa, "_google_tags", side_effect=typelib.FontError("offline")):
            self.assertEqual(self.names(klass="geometric"), ["Jost"])
            self.assertEqual(self.names(klass="grotesk"), ["Archivo", "Archivo Black", "Chivo"])
            self.assertEqual(self.names(klass="didone"), ["Bodoni Moda"])
            rows, notes = fa.search(klass="grotesk", catalog=self.CAT, langs=["en"])
            self.assertTrue(any("proxy" in n for n in notes), notes)
            with self.assertRaises(typelib.FontError):
                fa.search(klass="rounded", catalog=self.CAT, langs=["en"])

    def test_google_class_tags_when_available(self):
        tags = {"Chivo": {"/Sans/Grotesque": 100}, "Archivo": {"/Sans/Grotesque": 30},
                "Jost": {"/Sans/Geometric": 90}}
        with mock.patch.object(fa, "_google_tags", return_value=tags):
            self.assertEqual(self.names(klass="grotesk"), ["Chivo"])
            self.assertEqual(self.names(klass="sans", query="jost"), ["Jost"])

    def test_suggestions_same_category_without_defaults(self):
        cat = {"lang_index": ["tr_Latn"], "families": [
            {"family": "Roboto", "source": "google", "category": "sans-serif", "popularity": 1,
             "coverage": {"langs": "gA=="}, "ai_default": True},
            {"family": "Merriweather", "source": "google", "category": "serif", "popularity": 3,
             "coverage": {"langs": "gA=="}, "ai_default": False},
            {"family": "Playfair Display", "source": "google", "category": "serif", "popularity": 2,
             "coverage": {"langs": "gA=="}, "ai_default": True},
            {"family": "Arvo", "source": "google", "category": "serif", "popularity": 4,
             "coverage": {"langs": "gA=="}, "ai_default": False}]}
        self.assertEqual(fa.families_covering("tr_Latn", cat, category="serif", exclude=["Arvo"],
                                              skip_defaults=True), ["Merriweather"])


class TestCLI(TempCache):
    def run_cli(self, *argv):
        env = dict(os.environ, XDG_CACHE_HOME=self.tmp, PYTHONDONTWRITEBYTECODE="1")
        r = subprocess.run([sys.executable, BRAND, "fonts", *argv], capture_output=True, text=True, env=env,
                           stdin=subprocess.DEVNULL, timeout=120)
        return r.returncode, r.stdout, r.stderr

    def test_audit_gate_exit_and_budget(self):
        code, out, err = self.run_cli("audit", ARVO, "--langs", "tr")
        self.assertEqual(code, 1, err)
        self.assertLessEqual(len(out.encode("utf-8")), 1200)
        self.assertIn("GATE  type.coverage.tr_Latn", out)
        self.assertIn("figures proportional only", out)
        self.assertIn("result: FAIL", out)
        code, out, _ = self.run_cli("audit", OUTFIT, "--langs", "en", "--numbers")
        self.assertIn("figures tabular via tnum feature", out)

    def test_audit_json(self):
        code, out, _ = self.run_cli("audit", OUTFIT, "--langs", "en,tr", "--numbers", "--json")
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertTrue(data["passed"])
        self.assertEqual(data["schema"], identitylib.AUDIT_SCHEMA)
        self.assertEqual(data["counts"]["gate"], 0)

    def test_audit_needs_a_target(self):
        code, _, err = self.run_cli("audit")
        self.assertEqual(code, 2)
        self.assertIn("FAMILY", err)

    def test_class_list_and_unknown_class(self):
        code, out, _ = self.run_cli("search", "--class", "list")
        self.assertEqual(code, 0)
        self.assertIn("grotesque (grotesk", out)
        self.assertLessEqual(len(out.encode("utf-8")), 1200)
        code, _, err = self.run_cli("search", "--class", "blobby")
        self.assertEqual(code, 2)
        self.assertIn("valid classes", err)

    @unittest.skipUnless(os.path.isfile(typelib.CATALOG), "catalogue not built")
    def test_coverage_suggestion_avoids_ai_defaults(self):
        f = by_id(fa.audit(ARVO, ["tr"]))["type.coverage.tr_Latn"]
        names = f["suggested_fix"].split("e.g. ")[1].split(", ")
        self.assertEqual(len(names), 3)
        for n in names:
            rec = typelib.catalog_entry(n)
            self.assertEqual(rec["category"], "serif", n)
            self.assertFalse(rec["ai_default"], n)
            self.assertNotIn(typelib._norm(n), fa._ai_default_fonts())

    @unittest.skipUnless(os.path.isfile(typelib.CATALOG), "catalogue not built")
    def test_search_exact_name_first(self):
        code, out, _ = self.run_cli("search", "Chivo")
        self.assertEqual(code, 0)
        self.assertTrue(out.splitlines()[1].startswith("Chivo · "), out)

    @unittest.skipUnless(os.path.isfile(typelib.CATALOG), "catalogue not built")
    def test_search_budget(self):
        code, out, _ = self.run_cli("search", "--class", "serif", "--langs", "en,tr", "--numbers")
        self.assertEqual(code, 0)
        self.assertLessEqual(len(out.encode("utf-8")), 1200)
        rows = out.strip().splitlines()[1:]
        self.assertTrue(0 < len(rows) <= 13)
        self.assertTrue(all("tnum" in r for r in rows if " · " in r))


ARVO_TR = (
    "Arvo · user · OFL-1.1 · static 400\n"
    "x/H 0.683 · contrast 0.812 · I/l/1 IoU 0.854 · figures proportional only · langs tr_Latn\n"
    "GATE  type.coverage.tr_Latn: Arvo lacks Turkish base letters: Ğ İ Ş ğ ş  -> pick a serif that covers "
    "tr_Latn, e.g. Roboto Slab, Sanchez, Aleo\n"
    "WARN  type.weights: Arvo has < 2 usable weights as a text face (400); hierarchy will need faux bold\n"
    "INFO  type.coverage.tr_Latn.extended: Arvo lacks Turkish auxiliary/punctuation characters: "
    "Ă Ā Ĕ Ē Ĭ Ī Ŏ Ō Œ ẞ Ŭ Ū (+11)\n"
    "INFO  type.coverage.gf-latin-core: Arvo misses 113/319 GF Latin Core codepoints (reach beyond the brief's "
    "languages)\n"
    "INFO  type.web-weight: Arvo: ~13 KB WOFF2 for the brief's characters (per weight file; estimate)\n"
    "result: FAIL (1 gate, 1 warn, 3 info)\n")
ARVO_TR_FULL = (
    "Arvo · user · OFL-1.1 · static 400\n"
    "x/H 0.683 · contrast 0.812 · I/l/1 IoU 0.854 · figures proportional only · langs tr_Latn\n"
    "GATE  type.coverage.tr_Latn: Arvo lacks Turkish base letters: Ğ İ Ş ğ ş  -> pick a serif that covers "
    "tr_Latn, e.g. Roboto Slab, Sanchez, Aleo\n"
    "WARN  type.weights: Arvo has < 2 usable weights as a text face (400); hierarchy will need faux bold  "
    "-> use it for display only, or pick a family with 400 and 600/700\n"
    "INFO  type.coverage.tr_Latn.extended: Arvo lacks Turkish auxiliary/punctuation characters: "
    "Ă Ā Ĕ Ē Ĭ Ī Ŏ Ō Œ ẞ Ŭ Ū (+11)  -> fine if the brand never writes them (loanwords, names); else another family\n"
    "INFO  type.coverage.gf-latin-core: Arvo misses 113/319 GF Latin Core codepoints (reach beyond the brief's "
    "languages)  -> matters only if the brand may add more Latin-script languages\n"
    "INFO  type.web-weight: Arvo: ~13 KB WOFF2 for the brief's characters (per weight file; estimate)\n"
    "result: FAIL (1 gate, 1 warn, 3 info)\n"
    "file: {path}\n")
OUTFIT_EN_NUMBERS = (
    "Outfit · user · OFL-1.1 · variable wght\n"
    "x/H 0.68 · contrast 0.935 · I/l/1 IoU 0.931 · figures tabular via tnum feature · langs en_Latn\n"
    "WARN  type.confusables: Outfit: I/l look alike at small sizes (IoU 0.93 at 48 px)\n"
    "INFO  type.coverage.en_Latn.extended: Outfit lacks English auxiliary/punctuation characters: Ĕ Ĭ Ŏ ĕ ĭ ŏ ʻ\n"
    "INFO  type.web-weight: Outfit: ~28 KB WOFF2 for the brief's characters (one variable file, all weights; "
    "estimate)\n"
    "result: PASS (0 gate, 1 warn, 2 info)\n")


class TestBatchCLI(TempCache):
    """`fonts audit` with several families and `fonts search --class a,b`, through brand.py's own parser."""

    def setUp(self):
        super().setUp()
        import brand
        self.parser = brand.build_parser()
        # a second Arvo and a second Outfit at other paths, so a batch has three or more distinct files
        self.arvo2 = os.path.join(self.tmp, "arvo2", "Arvo-Regular.ttf")
        self.outfit2 = os.path.join(self.tmp, "outfit2", "Outfit[wght].ttf")
        for src, dst, ofl in ((ARVO, self.arvo2, "OFL-Arvo.txt"), (OUTFIT, self.outfit2, "OFL-Outfit.txt")):
            os.makedirs(os.path.dirname(dst))
            shutil.copy(src, dst)
            shutil.copy(os.path.join(FIXTURES, ofl), os.path.dirname(dst))

    def fonts(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        args = self.parser.parse_args(["fonts", *argv])
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = fa.cli_fonts(args)
        return code, out.getvalue(), err.getvalue()

    def sizeless(self, result):
        """(code, stdout, stderr) with the WOFF2 size estimate as ~N KB: the estimate depends on the installed
        compressor (brotli version), everything else on the line is pinned."""
        code, out, err = result
        self.assertRegex(out, r"type\.web-weight: \w+: ~\d+ KB WOFF2 ")
        return code, re.sub(r"~\d+ KB WOFF2", "~N KB WOFF2", out), err

    def test_single_family_output_is_unchanged(self):
        self.assertEqual(self.sizeless(self.fonts("audit", ARVO, "--langs", "tr")), self.sizeless((1, ARVO_TR, "")))
        self.assertEqual(self.sizeless(self.fonts("audit", ARVO, "--langs", "tr", "--full")),
                         self.sizeless((1, ARVO_TR_FULL.format(path=ARVO), "")))
        self.assertEqual(self.sizeless(self.fonts("audit", OUTFIT, "--langs", "en", "--numbers")),
                         self.sizeless((0, OUTFIT_EN_NUMBERS, "")))
        code, out, _ = self.fonts("audit", ARVO, "--langs", "tr", "--json")
        data = json.loads(out)
        self.assertEqual((code, data["schema"], data["passed"], data["counts"]),
                         (1, identitylib.AUDIT_SCHEMA, False, {"gate": 1, "warn": 1, "info": 3}))
        self.assertNotIn("families", data)
        with mock.patch.object(typelib, "google_family",
                               side_effect=typelib.FontError("'Nope Sans' is not a Google Fonts family")):
            self.assertEqual(self.fonts("audit", "Nope Sans"),
                             (2, "", "error: 'Nope Sans' is not a Google Fonts family\n"))

    def test_three_families_one_call_three_summary_lines(self):
        code, out, err = self.fonts("audit", ARVO, OUTFIT, self.outfit2, "--langs", "tr")
        self.assertEqual(code, 0, err)
        lines = out.splitlines()
        self.assertEqual(lines[0], "Arvo · user · OFL-1.1 · static 400 · FAIL (1 gate, 1 warn)")
        self.assertTrue(lines[1].startswith("GATE  type.coverage.tr_Latn: Arvo lacks Turkish base letters"), out)
        summaries = [ln for ln in lines if ln.startswith("Outfit · user · OFL-1.1 · variable wght · PASS (0 gate, ")]
        self.assertEqual(len(summaries), 2, out)
        self.assertEqual(lines[-1], "result: 2 of 3 pass")
        self.assertNotIn("INFO", out)
        self.assertLessEqual(len(out.encode("utf-8")), 1200)

    def test_one_failing_family_does_not_fail_the_call(self):
        code, out, _ = self.fonts("audit", ARVO, OUTFIT, "--langs", "tr")
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines()[-1], "result: 1 of 2 pass")

    def test_all_failing_is_exit_1(self):
        code, out, _ = self.fonts("audit", ARVO, self.arvo2, "--langs", "tr")
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines()[-1], "result: 0 of 2 pass")
        self.assertEqual(out.count("· FAIL (1 gate, 1 warn)"), 2, out)

    def test_unknown_family_is_a_fail_line_and_the_rest_run(self):
        with mock.patch.object(typelib, "google_family",
                               side_effect=typelib.FontError("'Nope Sans' is not a Google Fonts family")):
            code, out, err = self.fonts("audit", "Nope Sans", OUTFIT, "--langs", "en")
        self.assertEqual(code, 0, err)
        lines = out.splitlines()
        self.assertTrue(lines[0].startswith("FAIL  Nope Sans not found"), out)
        self.assertTrue(lines[1].startswith("Outfit · user · OFL-1.1 · variable wght · PASS"), out)
        self.assertEqual(lines[-1], "result: 1 of 2 pass")
        code, _, _ = self.fonts("audit", "--langs", "en")
        self.assertEqual(code, 2)

    def test_json_of_a_batch_parses_and_counts(self):
        with mock.patch.object(typelib, "google_family",
                               side_effect=typelib.FontError("'Nope Sans' is not a Google Fonts family")):
            code, out, _ = self.fonts("audit", ARVO, OUTFIT, "Nope Sans", "--langs", "tr", "--json")
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(data["passed"], 1)
        self.assertEqual(len(data["families"]), 3)
        arvo, outfit, nope = data["families"]
        self.assertEqual((arvo["schema"], arvo["passed"], arvo["facts"]["family"]),
                         (identitylib.AUDIT_SCHEMA, False, "Arvo"))
        self.assertTrue(outfit["passed"])
        self.assertFalse(nope["passed"])
        self.assertIn("not a Google Fonts family", nope["error"])

    def test_full_batch_prints_each_block(self):
        code, out, _ = self.fonts("audit", ARVO, OUTFIT, "--langs", "tr", "--full")
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith(ARVO_TR_FULL.format(path=ARVO)), out)
        self.assertIn("\nOutfit · user · OFL-1.1 · variable wght\n", out)
        self.assertIn(f"file: {OUTFIT}\n", out)
        self.assertEqual(out.splitlines()[-1], "result: 1 of 2 pass")

    @unittest.skipUnless(os.path.isfile(typelib.CATALOG), "catalogue not built")
    def test_two_classes_are_grouped_with_six_rows_each(self):
        code, out, err = self.fonts("search", "--class", "sans,serif")
        self.assertEqual(code, 0, err)
        lines = out.splitlines()
        heads = [i for i, ln in enumerate(lines) if ln.startswith("== ")]
        self.assertEqual(len(heads), 2, out)
        self.assertRegex(lines[heads[0]], r"^== sans \(\d+ families\)$")
        self.assertRegex(lines[heads[1]], r"^== serif \(\d+ families\)$")
        sans_rows = [ln for ln in lines[heads[0] + 1:heads[1]] if " · " in ln]
        serif_rows = [ln for ln in lines[heads[1] + 1:] if " · " in ln]
        self.assertEqual((len(sans_rows), len(serif_rows)), (6, 6), out)
        self.assertTrue(all(" · sans-serif · " in r for r in sans_rows), sans_rows)
        self.assertTrue(all(" · serif · " in r for r in serif_rows), serif_rows)
        self.assertLessEqual(len(out.encode("utf-8")), 1200)
        code, out, _ = self.fonts("search", "--class", "sans,serif", "--json")
        data = json.loads(out)
        self.assertEqual(sorted(data["classes"]), ["sans", "serif"])
        self.assertEqual(len(data["classes"]["sans"]["families"]), 6)
        self.assertGreater(data["classes"]["serif"]["count"], 6)
        # one class keeps today's shape: up to 12 rows, a count/families/notes object
        code, out, _ = self.fonts("search", "--class", "serif")
        self.assertNotIn("== ", out)
        self.assertEqual(len([ln for ln in out.splitlines()[1:] if " · " in ln]), 12)
        data = json.loads(self.fonts("search", "--class", "serif", "--json")[1])
        self.assertEqual(sorted(data), ["count", "families", "notes"])

    def test_unknown_class_in_a_list_is_exit_2(self):
        code, out, err = self.fonts("search", "--class", "sans,blobby")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("valid classes: sans, serif", err)

    def test_search_query_words_are_joined(self):
        args = self.parser.parse_args(["fonts", "search", "Roboto", "Slab"])
        with mock.patch.object(fa, "search", return_value=([], [])) as s, \
                contextlib.redirect_stdout(io.StringIO()):
            fa.cli_fonts(args)
        self.assertEqual(s.call_args[0][0], "Roboto Slab")


@unittest.skipUnless(NETWORK, "network test (BI_NETWORK_TESTS=1)")
class TestNetwork(TempCache):
    def test_fraunces_en_tr(self):
        fs = fa.audit("Fraunces", ["en", "tr"])
        self.assertEqual([f["id"] for f in fs if f["severity"] == "gate"], [])
        self.assertNotIn("type.license", by_id(fs))

    def test_google_licence_mismatch(self):
        f = by_id(fa.audit("Fraunces", ["en"], license="Apache-2.0"))["type.license-mismatch"]
        self.assertEqual(f["measured"], "OFL-1.1")
        self.assertIn("Google Fonts catalogue", f["message"])

    def test_fraunces_numbers_gate(self):
        self.assertEqual(by_id(fa.audit("Fraunces", ["en"], numbers=True))["type.tnum"]["severity"], "gate")

    def test_unknown_family(self):
        with self.assertRaises(typelib.FontError):
            fa.audit("Definitely Not A Font Family", ["en"])

    @unittest.skipUnless(os.path.isfile(typelib.CATALOG), "catalogue not built")
    def test_mood_uses_runtime_tags_in_cache(self):
        rows, notes = fa.search(mood="calm", langs=["en"])
        self.assertTrue(rows)
        self.assertTrue((typelib.cache_root() / "gf-tags" / "families.csv").is_file())
        self.assertTrue(any("limited evidence" in n for n in notes))


if __name__ == "__main__":
    unittest.main()
