"""Tests for skills/brand-identity/scripts/workflow.py: the selection record (WORK/selection.json) and how
`brand.py kit` resolves its target (a set folder, or a work folder and a set id)."""
import contextlib
import importlib.util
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
DEMO = os.path.join(ROOT, "skills", "brand-identity", "templates", "demo")
BRAND = os.path.join(SCRIPTS, "brand.py")
sys.dont_write_bytecode = True
sys.path.insert(0, SCRIPTS)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fake_components import offline as _offline, restore as _restore  # noqa: E402
import brand  # noqa: E402
import kit_build as kb  # noqa: E402
import render_png as rp  # noqa: E402
import workflow  # noqa: E402

HEAVY = ("fontTools", "pathops", "uharfbuzz", "cdplib", "render_png", "kit_build", "pipeline", "logo_audit")
BROWSER = rp.find_browser()
HAS_FT = importlib.util.find_spec("fontTools") is not None


def copy_demo(tmp):
    work = os.path.join(tmp, "ferrow")
    shutil.copytree(DEMO, work)
    return work


def read_record(work):
    with open(os.path.join(work, "selection.json"), encoding="utf-8") as fh:
        return json.load(fh)


def run_brand(*args):
    return subprocess.run([sys.executable, BRAND, *args], capture_output=True, text=True,
                          stdin=subprocess.DEVNULL, timeout=600)


def kit_line(stdout):
    return [ln for ln in stdout.splitlines() if ln.startswith("kit: ")]


class TestSelectionRecord(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bi-wf-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.work = copy_demo(self.tmp)

    def test_write_then_read(self):
        self.assertIsNone(workflow.read_selection(self.work))
        self.assertTrue(workflow.write_selection(self.work, "B"))
        self.assertEqual(read_record(self.work), {"schema": "brand-identity/selection@1", "set": "B"})
        self.assertEqual(workflow.SELECTION_SCHEMA, "brand-identity/selection@1")
        self.assertEqual(workflow.read_selection(self.work), "B")
        self.assertFalse(workflow.write_selection(self.work, "B"))
        self.assertTrue(workflow.write_selection(self.work, "A"))
        self.assertEqual(workflow.read_selection(self.work), "A")

    def test_broken_or_dangling_record_reads_as_none(self):
        path = os.path.join(self.work, "selection.json")
        for content in ("{not json", json.dumps(["A"]), json.dumps({"schema": workflow.SELECTION_SCHEMA}),
                        json.dumps({"schema": workflow.SELECTION_SCHEMA, "set": "Z"})):
            with self.subTest(content=content):
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(content)
                self.assertIsNone(workflow.read_selection(self.work))


class TestKitTarget(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bi-wf-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.work = copy_demo(self.tmp)

    def test_table(self):
        work = os.path.abspath(self.work)
        self.assertEqual(workflow.kit_target(os.path.join(self.work, "sets", "A"), None), (work, "A"))
        self.assertEqual(workflow.kit_target(self.work, "a"), (work, "A"))
        workflow.write_selection(self.work, "B")
        self.assertEqual(workflow.kit_target(self.work, None), (work, "B"))

    def test_no_record_and_no_set_is_an_error(self):
        with self.assertRaises(ValueError) as cm:
            workflow.kit_target(self.work, None)
        self.assertEqual(str(cm.exception), "no set chosen: the user picks a set first; then: brand.py kit WORK X")

    def test_unknown_set_names_the_sets_there_are(self):
        with self.assertRaises(ValueError) as cm:
            workflow.kit_target(self.work, "Z")
        self.assertIn("A, B, C", str(cm.exception))


class TestImport(unittest.TestCase):
    def test_import_loads_no_heavy_module(self):
        code = (f"import json, sys; sys.path.insert(0, {SCRIPTS!r}); import workflow; "
                "print(json.dumps(sorted(sys.modules)))")
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        loaded = json.loads(r.stdout)
        self.assertEqual([m for m in loaded if m.split(".")[0] in HEAVY], [])


@unittest.skipUnless(BROWSER and HAS_FT, "needs a Chromium-based browser and fontTools")
class TestKitCli(unittest.TestCase):
    """`brand.py kit` in a child process, offline (its own empty font cache, the tokens target only)."""

    def setUp(self):
        _offline()
        self.addCleanup(_restore)
        self.tmp = tempfile.mkdtemp(prefix="bi-wf-kit-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.work = copy_demo(self.tmp)
        self.kit = os.path.join(self.work, "kit")

    def test_three_ways_to_name_the_set(self):
        lines = []
        for args in ((self.work, "A"), (self.work, "--set", "A"), (os.path.join(self.work, "sets", "A"),)):
            with self.subTest(args=args):
                if os.path.exists(os.path.join(self.work, "selection.json")):
                    os.remove(os.path.join(self.work, "selection.json"))
                r = run_brand("kit", *args, "--only", "tokens")
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                lines.append(kit_line(r.stdout))
                self.assertEqual(read_record(self.work)["set"], "A")
        self.assertEqual(len(lines[0]), 1, lines)
        self.assertEqual(lines[0], lines[1])
        self.assertEqual(lines[0], lines[2])

    def test_no_set_chosen_exits_2_and_builds_nothing(self):
        r = run_brand("kit", self.work)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("no set chosen", r.stderr)
        self.assertFalse(os.path.exists(self.kit))

    def test_naming_another_set_moves_the_record(self):
        workflow.write_selection(self.work, "A")
        r = run_brand("kit", self.work, "B", "--only", "tokens")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(read_record(self.work)["set"], "B")
        self.assertTrue(os.path.isdir(os.path.join(self.kit, "B")))

    def test_set_and_option_that_disagree_exit_2(self):
        r = run_brand("kit", self.work, "A", "--set", "B", "--only", "tokens")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertFalse(os.path.exists(self.kit))

    def test_a_selection_that_builds_nothing_is_refused(self):
        r = run_brand("kit", self.work, "A", "--skip", "pages,fonts,tokens,logo")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("pages, fonts, tokens, logo", r.stderr)
        self.assertFalse(os.path.exists(self.kit))
        with self.assertRaises(ValueError):
            kb.selection(skip=["pages", "fonts", "tokens", "logo"])


@unittest.skipUnless(BROWSER and HAS_FT, "needs a Chromium-based browser and fontTools")
class TestKitFullBuild(unittest.TestCase):
    """Whole kits, in process and offline."""

    def setUp(self):
        _offline()
        self.addCleanup(_restore)
        self.tmp = tempfile.mkdtemp(prefix="bi-wf-full-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.work = copy_demo(self.tmp)

    def _brand(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = brand.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_a_v11_kit_without_manifest_or_record_builds_as_before(self):
        set_a = os.path.join(self.work, "sets", "A")
        kb.build(set_a)
        kit = os.path.join(self.work, "kit", "A")
        os.remove(os.path.join(kit, kb.MANIFEST))
        orphan = os.path.join(kit, "pages", "99-orphan.png")
        with open(orphan, "w", encoding="utf-8") as fh:
            fh.write("old")
        self.assertFalse(os.path.exists(os.path.join(self.work, "selection.json")))
        code, out, err = self._brand("kit", set_a)
        self.assertEqual(code, 0, out + err)
        self.assertIn(f"kit: {kit} (8 pages)", out)
        self.assertFalse(os.path.exists(orphan))
        self.assertTrue(os.path.isfile(os.path.join(kit, kb.MANIFEST)))
        self.assertEqual(read_record(self.work), {"schema": "brand-identity/selection@1", "set": "A"})

    def test_json_stdout_is_one_whole_object(self):
        code, out, err = self._brand("kit", self.work, "A", "--json")
        self.assertEqual(code, 0, out + err)
        data = json.loads(out)
        self.assertEqual(data["kit"], os.path.join(os.path.abspath(self.work), "kit", "A"))
        self.assertEqual(len(data["pages"]), 8)


if __name__ == "__main__":
    unittest.main()
