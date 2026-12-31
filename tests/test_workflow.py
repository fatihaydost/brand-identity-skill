"""Tests for skills/brand-identity/scripts/workflow.py: the selection record (WORK/selection.json) and how
`brand.py kit` resolves its target (a set folder, or a work folder and a set id)."""
import contextlib
import importlib.util
import io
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
TEMPLATES = os.path.join(ROOT, "skills", "brand-identity", "templates")
DEMO = os.path.join(TEMPLATES, "demo")
BRAND = os.path.join(SCRIPTS, "brand.py")
sys.dont_write_bytecode = True
sys.path.insert(0, SCRIPTS)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.append(os.path.join(ROOT, "tools"))

from fake_components import offline as _offline, restore as _restore  # noqa: E402
import bench_build  # noqa: E402
import brand  # noqa: E402
import kit_build as kb  # noqa: E402
import render_png as rp  # noqa: E402
import workflow  # noqa: E402
import identity_board  # noqa: E402
import logo_audit  # noqa: E402

HEAVY = ("fontTools", "pathops", "uharfbuzz", "browserlib", "render_png", "kit_build", "pipeline", "logo_audit")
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


def windows_open(real_open):
    """open() with Windows' text-mode default: a write without newline= turns each "\\n" into "\\r\\n"."""
    def fake(file, mode="r", *args, **kwargs):
        if "b" not in mode and set(mode) & set("wax") and len(args) < 4 and kwargs.get("newline") is None:
            kwargs["newline"] = "\r\n"
        return real_open(file, mode, *args, **kwargs)
    return fake


class TestSelectionRecord(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bi-wf-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.work = copy_demo(self.tmp)

    def test_write_then_read(self):
        self.assertIsNone(workflow.read_selection(self.work))
        self.assertTrue(workflow.write_selection(self.work, "B"))
        self.assertEqual(read_record(self.work), {"schema": "brand-identity/selection@1", "set": "B"})
        with open(os.path.join(self.work, workflow.SELECTION_FILE), "rb") as fh:
            self.assertTrue(fh.read().endswith(b"}\n"))  # a text file: one final newline
        self.assertEqual(workflow.SELECTION_SCHEMA, "brand-identity/selection@1")
        self.assertEqual(workflow.read_selection(self.work), "B")
        self.assertFalse(workflow.write_selection(self.work, "B"))
        self.assertTrue(workflow.write_selection(self.work, "A"))
        self.assertEqual(workflow.read_selection(self.work), "A")

    def test_records_are_the_same_bytes_on_windows(self):
        """selection.json (freshness.write_if_changed: also the kit manifest and build records) and the logo sheet
        record, written under Windows' text-mode newline: no "\\r" reaches the file."""
        import builtins
        with mock.patch("builtins.open", windows_open(builtins.open)):
            self.assertTrue(workflow.write_selection(self.work, "B"))
            workflow.note_logo_sheet(self.work, ["A"])
        for name in (workflow.SELECTION_FILE, workflow.LOGO_RECORD):
            with open(os.path.join(self.work, name), "rb") as fh:
                data = fh.read()
            self.assertNotIn(b"\r", data, name)
        self.assertTrue(data.startswith(b'{"marks": '), data)  # the logo record was written
        with open(os.path.join(self.work, workflow.SELECTION_FILE), "rb") as fh:
            self.assertEqual(fh.read(), b'{\n "schema": "brand-identity/selection@1",\n "set": "B"\n}\n')

    def test_broken_or_dangling_record_reads_as_none(self):
        path = os.path.join(self.work, "selection.json")
        for content in ("{not json", json.dumps(["A"]), json.dumps({"schema": workflow.SELECTION_SCHEMA}),
                        json.dumps({"schema": workflow.SELECTION_SCHEMA, "set": "Z"})):
            with self.subTest(content=content):
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(content)
                self.assertIsNone(workflow.read_selection(self.work))

    def test_clear_removes_selection(self):
        self.assertFalse(workflow.clear_selection(self.work))
        workflow.write_selection(self.work, "A")
        self.assertTrue(workflow.clear_selection(self.work))
        self.assertIsNone(workflow.read_selection(self.work))
        self.assertFalse(workflow.clear_selection(self.work))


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



READS = ("cohesion.md", "type.md", "logo.md", "ai-defaults.md")
INIT = "init NAME --sets 3 --langs …"


def write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh)


def touch(path, t):
    """Create path when missing and set its modification time to t (seconds)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if not os.path.exists(path):
        open(path, "wb").close()
    os.utime(path, (t, t))


def in_process(*argv):
    """brand.main in this process: (exit code, stdout, stderr); SystemExit counts as the exit code."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = brand.main(list(argv))
        except SystemExit as e:
            code = e.code
    return code, out.getvalue(), err.getvalue()


class NextStep(unittest.TestCase):
    """workflow.next_step over work folders built by writing files (no browser)."""

    T0 = 1_700_000_000

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bi-next-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    # --- folder states, each one row further down the table

    def drafted(self, work=None):
        """Row 4: the demo brief and set folders with the example draft as sets.json (validate finds nothing)."""
        work = work or os.path.join(self.tmp, "ferrow")
        shutil.copytree(DEMO, work)
        shutil.copy(os.path.join(TEMPLATES, "sets.example.json"), os.path.join(work, "sets.json"))
        for name in ("brief.json", "sets.json"):
            touch(os.path.join(work, name), self.T0)
        return work

    def set_brief(self, work, **modes):
        path = os.path.join(work, "brief.json")
        with open(path, encoding="utf-8") as fh:
            brief = json.load(fh)
        brief["components"].update(modes)
        write_json(path, brief)
        touch(path, self.T0)

    def sheet(self, work):
        """Row 5: a contact sheet newer than sets.json."""
        touch(os.path.join(work, workflow.LOGO_SHEET), self.T0 + 10)
        return work

    def board(self, work):
        """Row 6: a board and its record newer than the draft and the brief."""
        touch(os.path.join(work, workflow.BOARD), self.T0 + 20)
        touch(os.path.join(work, workflow.BOARD_CACHE), self.T0 + 20)
        return work

    def audits(self, work, gates=None):
        """Every set's identity.json with an audit (gates: {set id: number of gates}), written at T0 + 30."""
        for sid in ("A", "B", "C"):
            path = os.path.join(work, "sets", sid, "identity.json")
            with open(path, encoding="utf-8") as fh:
                ident = json.load(fh)
            n = (gates or {}).get(sid, 0)
            ident["audit"] = {"schema": "brand-identity/audit@1", "passed": n == 0,
                              "counts": {"gate": n, "warn": 0, "info": 0}, "findings": []}
            write_json(path, ident)
            touch(path, self.T0 + 30)
        return work

    def built(self, work=None):
        """Row 7: drafted, logos and build done, every audit clean."""
        return self.audits(self.board(self.sheet(self.drafted(work))))

    def kit(self, work, sid, t):
        touch(os.path.join(work, "kit", sid, kb.MANIFEST), t)

    def assertStep(self, step, command, read=(), stop=False):
        self.assertEqual((step.command, step.read, step.stop), (command, read, stop), step)

    # --- the nine rows

    def test_no_brief_says_init(self):
        work = os.path.join(self.tmp, "empty")
        os.makedirs(work)
        self.assertStep(workflow.next_step(work), INIT)
        self.assertStep(workflow.next_step(os.path.join(self.tmp, "missing")), INIT)
        with open(os.path.join(work, "brief.json"), "w", encoding="utf-8") as fh:
            fh.write("{not json")
        self.assertStep(workflow.next_step(work), INIT)

    def test_empty_draft_says_schema(self):
        code, _out, _err = in_process("init", "Acme", "--root", self.tmp)
        self.assertEqual(code, 0)
        work = os.path.join(self.tmp, "acme")
        W = shlex.quote(work)
        step = workflow.next_step(work)
        self.assertStep(step, "schema sets", READS + ("color.md",))
        self.assertEqual(step.why, f"write every set in {shlex.quote(os.path.join(work, 'sets.json'))}, "
                                   f"then validate {W}")
        os.remove(os.path.join(work, "sets.json"))
        self.assertStep(workflow.next_step(work), "schema sets", READS + ("color.md",))

    def test_palette_kept_does_not_send_to_color_md(self):
        code, _out, _err = in_process("init", "Acme", "--root", self.tmp, "--state", "palette=keep")
        self.assertEqual(code, 0)
        self.assertStep(workflow.next_step(os.path.join(self.tmp, "acme")), "schema sets", READS)

    def test_draft_with_gates_says_validate(self):
        work = self.drafted()
        path = os.path.join(work, "sets.json")
        with open(path, encoding="utf-8") as fh:
            draft = json.load(fh)
        draft["sets"][0]["identity"]["type"]["text"]["family"] = "Intr"
        write_json(path, draft)
        step = workflow.next_step(work)
        self.assertStep(step, f"validate {shlex.quote(work)}")
        self.assertEqual(step.why, "1 problems in the draft")

    def test_broken_sets_json_says_validate(self):
        work = self.drafted()
        with open(os.path.join(work, "sets.json"), "w", encoding="utf-8") as fh:
            fh.write('{"schema": "brand-identity/sets@1", "sets": [')
        self.assertStep(workflow.next_step(work), f"validate {shlex.quote(work)}")

    def test_no_sheet_says_logos(self):
        work = self.drafted()
        self.assertStep(workflow.next_step(work), f"logos {shlex.quote(work)}")
        touch(os.path.join(work, workflow.LOGO_SHEET), self.T0 - 10)  # older than sets.json
        self.assertStep(workflow.next_step(work), f"logos {shlex.quote(work)}")

    def mixed(self, work, differs_by="", logo_from="A", type_from="A"):
        """brand.py mix's entry D in sets.json (mixed_from, the logo and type of existing sets), saved at T0 + 50."""
        path = os.path.join(work, "sets.json")
        with open(path, encoding="utf-8") as fh:
            draft = json.load(fh)
        by_id = {e["identity"]["set"]["id"]: e for e in draft["sets"]}
        entry = json.loads(json.dumps(by_id[logo_from]))
        entry["identity"]["type"] = json.loads(json.dumps(by_id[type_from]["identity"]["type"]))
        entry["identity"]["set"].update(id="D", differs_by=differs_by,
                                        mixed_from={"logo": logo_from, "type": type_from, "palette": "B"})
        draft["sets"].append(entry)
        write_json(path, draft)
        touch(path, self.T0 + 50)
        return work

    def test_a_mixed_set_without_differs_by_says_build_it(self):
        work = self.mixed(self.built())
        step = workflow.next_step(work)
        self.assertStep(step, f"build {shlex.quote(work)} --sets D")
        self.assertEqual(step.why, "write set D's differs_by in sets.json first (document language)")

    def test_a_mix_of_drawn_marks_skips_logos(self):
        work = self.drafted()
        workflow.note_logo_sheet(work, ["A", "B", "C"])
        work = self.mixed(self.audits(self.board(self.sheet(work))), differs_by="Warmer than the field.")
        self.assertStep(workflow.next_step(work), f"build {shlex.quote(work)}")

    def test_a_mix_that_makes_a_new_mark_says_logos(self):
        work = self.drafted()
        workflow.note_logo_sheet(work, ["A", "B", "C"])
        work = self.mixed(self.audits(self.board(self.sheet(work))), differs_by="Warmer.", type_from="B")
        self.assertStep(workflow.next_step(work), f"logos {shlex.quote(work)}")

    def test_without_a_sheet_record_a_newer_draft_says_logos(self):
        work = self.mixed(self.built(), differs_by="Warmer than the field.")
        self.assertStep(workflow.next_step(work), f"logos {shlex.quote(work)}")

    def test_logo_none_skips_logos(self):
        work = self.drafted()
        self.set_brief(work, logo="none")
        self.assertStep(workflow.next_step(work), f"build {shlex.quote(work)}")

    def test_no_board_says_build(self):
        work = self.sheet(self.drafted())
        self.assertStep(workflow.next_step(work), f"build {shlex.quote(work)}")
        self.board(work)
        touch(os.path.join(work, "sets.json"), self.T0 + 25)  # the draft changed after the board
        self.sheet(work)
        touch(os.path.join(work, workflow.LOGO_SHEET), self.T0 + 26)
        self.assertStep(workflow.next_step(work), f"build {shlex.quote(work)}")

    def test_set_never_built_counts_as_no_board(self):
        work = self.board(self.sheet(self.drafted()))  # the demo's identity.json files have audit null
        self.assertStep(workflow.next_step(work), f"build {shlex.quote(work)}")

    def test_sets_folder_removed_with_board_left_says_build(self):
        work = self.built()
        shutil.rmtree(os.path.join(work, "sets"))
        self.assertStep(workflow.next_step(work), f"build {shlex.quote(work)}")

    def test_gates_in_audit_say_build_those_sets(self):
        work = self.audits(self.board(self.sheet(self.drafted())), {"A": 2, "C": 1})
        step = workflow.next_step(work)
        self.assertStep(step, f"build {shlex.quote(work)} --sets A,C")
        self.assertEqual(step.why, "fix the gates of A, C in sets.json first")

    def test_no_pick_says_stop(self):
        work = self.built()
        step = workflow.next_step(work)
        self.assertStep(step, "", stop=True)
        self.assertEqual(step.why, "show the board and wait: the user picks a set or asks for a mix; "
                                   f"then kit {shlex.quote(work)} X")

    def test_stale_kit_says_kit(self):
        work = self.built()
        workflow.write_selection(work, "B")
        W = shlex.quote(work)
        step = workflow.next_step(work)
        self.assertStep(step, f"kit {W} B", ("kit.md",))
        self.assertEqual(step.why, "add 1–2 misuses first")
        self.kit(work, "B", self.T0 + 29)  # older than sets/B/identity.json
        self.assertStep(workflow.next_step(work), f"kit {W} B", ("kit.md",))

    def test_fresh_kit_says_done(self):
        work = self.built()
        workflow.write_selection(work, "B")
        self.kit(work, "B", self.T0 + 40)
        step = workflow.next_step(work)
        self.assertStep(step, "", stop=True)
        self.assertEqual(step.why, f"the kit is in {shlex.quote(os.path.join(work, 'kit', 'B'))}")

    def kit_result(self, work, sid, passed, gates=()):
        """A kit manifest newer than the set, with its result (gates: the ids of gate findings)."""
        findings = [{"id": g, "severity": "gate"} for g in gates] + [{"id": "i18n.missing", "severity": "warn"}]
        write_json(os.path.join(work, "kit", sid, kb.MANIFEST), {"schema": kb.MANIFEST_SCHEMA, "files": [],
                                                                  "result": {"passed": passed, "findings": findings}})
        touch(os.path.join(work, "kit", sid, kb.MANIFEST), self.T0 + 40)

    def test_gated_kit_says_kit_with_the_gate_ids(self):
        work = self.built()
        workflow.write_selection(work, "B")
        self.kit_result(work, "B", False, ("text-overflow", "kit-page-count", "text-overflow"))
        step = workflow.next_step(work)
        self.assertStep(step, f"kit {shlex.quote(work)} B", ("kit.md",))
        self.assertEqual(step.why, "fix the kit gates: text-overflow, kit-page-count")

    def test_passed_kit_says_done(self):
        work = self.built()
        workflow.write_selection(work, "B")
        self.kit_result(work, "B", True)
        step = workflow.next_step(work)
        self.assertStep(step, "", stop=True)
        self.assertEqual(step.why, f"the kit is in {shlex.quote(os.path.join(work, 'kit', 'B'))}")

    def test_v11_kit_without_record_is_done(self):
        work = self.built()
        kit = os.path.join(work, "kit", "A")
        os.makedirs(os.path.join(kit, "pages"))
        touch(os.path.join(kit, "pages", "01-cover.png"), self.T0 + 5)  # no manifest, older than the set
        step = workflow.next_step(work)
        self.assertStep(step, "", stop=True)
        self.assertEqual(step.why, f"the kit is in {shlex.quote(kit)}")

    def test_cleared_selection_after_v12_kit_asks_user_to_pick_again(self):
        work = self.built()
        workflow.write_selection(work, "A")
        self.kit(work, "A", self.T0 + 40)
        workflow.clear_selection(work)
        step = workflow.next_step(work)
        self.assertStep(step, "", stop=True)
        self.assertEqual(step.why, "show the board and wait: the user picks a set or asks for a mix; "
                                   f"then kit {shlex.quote(work)} X")

    # --- paths, the line, the fixed rows

    def test_path_with_spaces_and_letters_round_trips(self):
        work = self.sheet(self.drafted(os.path.join(self.tmp, "Çalışma Klasörü", "acme co")))
        cmd = shlex.split(workflow.next_step(work).command)
        self.assertEqual(cmd, ["build", work])
        old = os.getcwd()
        os.chdir(os.path.join(self.tmp, "Çalışma Klasörü"))
        self.addCleanup(os.chdir, old)
        self.assertEqual(shlex.split(workflow.next_step("acme co").command), ["build", "acme co"])

    def test_line_shapes(self):
        work = self.drafted()
        W = shlex.quote(work)
        self.assertEqual(workflow.next_line(workflow.next_step(work)), f"next: brand.py logos {W}")
        self.assertTrue(workflow.next_line(workflow.next_step(self.built(os.path.join(self.tmp, "done")))).startswith(
            "next: STOP · show the board and wait: "))
        step = workflow.Step("schema sets", READS, False, "write every set in W/sets.json, then validate W")
        self.assertEqual(workflow.next_line(step), "next: brand.py schema sets · read: cohesion.md, type.md, "
                                                   "logo.md, ai-defaults.md · write every set in W/sets.json, "
                                                   "then validate W")

    def test_line_fits_240_bytes(self):
        # no trailing space: Windows drops it when it makes the folder, then cannot find the path through it
        root = os.path.join(self.tmp, " ".join(["a very long folder name"] * 4), "Çalışma Klasörü")
        os.makedirs(root)
        lines = []
        empty = os.path.join(root, "empty")
        os.makedirs(empty)
        lines.append(workflow.next_step(empty))  # 1
        in_process("init", "Acme Co", "--root", root)
        lines.append(workflow.next_step(os.path.join(root, "acme-co")))  # 2
        w3 = self.drafted(os.path.join(root, "w3"))
        with open(os.path.join(w3, "sets.json"), "w", encoding="utf-8") as fh:
            fh.write("[")
        lines.append(workflow.next_step(w3))  # 3
        lines.append(workflow.next_step(self.drafted(os.path.join(root, "w4"))))  # 4
        lines.append(workflow.next_step(self.sheet(self.drafted(os.path.join(root, "w5")))))  # 5
        lines.append(workflow.next_step(self.audits(self.board(self.sheet(self.drafted(os.path.join(root, "w6")))),
                                                    {"A": 1, "B": 1, "C": 1})))  # 6
        lines.append(workflow.next_step(self.built(os.path.join(root, "w7"))))  # 7
        w8 = self.built(os.path.join(root, "w8"))
        workflow.write_selection(w8, "A")
        lines.append(workflow.next_step(w8))  # 8
        self.kit(w8, "A", self.T0 + 40)
        lines.append(workflow.next_step(w8))  # 9
        self.assertEqual(len({s.command.split(" ")[0] for s in lines if s.command}), 6, lines)
        for step in lines:
            line = workflow.next_line(step)
            with self.subTest(line=line):
                self.assertLessEqual(len(line.encode("utf-8")), 240)
                self.assertNotIn("\n", line)
                self.assertTrue(line.startswith("next: "))
                if step.command:
                    self.assertTrue(line.startswith(f"next: brand.py {step.command}"))

    def test_a_long_command_is_never_cut(self):
        """Only the reason is cut: a command longer than the line still parses (shlex) and is whole."""
        work = os.path.join(self.tmp, *["Çalışma Klasörü ğüşıöç"] * 12, "acme co")
        step = workflow.Step(f"build {shlex.quote(work)} --sets D", ("kit.md",), False, "ş" * 300)
        line = workflow.next_line(step)
        self.assertGreater(len(f"next: brand.py {step.command}".encode("utf-8")), 240)
        self.assertEqual(line, f"next: brand.py {step.command}")
        self.assertEqual(shlex.split(line.removeprefix("next: brand.py ")), ["build", work, "--sets", "D"])
        short = workflow.Step(f"build {shlex.quote(work[:80])}", (), False, "ş" * 300)
        line = workflow.next_line(short)
        self.assertLessEqual(len(line.encode("utf-8")), 240)
        self.assertTrue(line.startswith(f"next: brand.py {short.command} · ş"), line)
        self.assertTrue(line.endswith("…"))

    def test_file_names_match_the_commands_that_write_them(self):
        work = os.path.join(self.tmp, "w")
        self.assertEqual(workflow.LOGO_SHEET, logo_audit.SHEET_NAME)
        self.assertEqual(workflow.BOARD, identity_board.BOARD_PNG)
        self.assertEqual(os.path.join(work, workflow.BOARD_CACHE), identity_board.board_cache(work))
        self.assertEqual(workflow.KIT_MANIFEST, kb.MANIFEST)

    def test_never_raises(self):
        step = workflow.next_step(12)  # not a path
        self.assertStep(step, "check")
        self.assertTrue(step.why)

    def test_fixed_rows_without_a_work_folder(self):
        self.assertStep(workflow.next_step(None, "check"), INIT)
        self.assertStep(workflow.next_step(None, "schema"), "validate WORK")
        step = workflow.next_step(None, "fonts")
        self.assertStep(step, "")
        self.assertEqual(workflow.next_line(step), "next: write the chosen families in sets.json")


class NextLineFromBrand(unittest.TestCase):
    """The next: line brand.main prints after a command, and `brand.py next`."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bi-next-cli-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def drafted(self):
        work = os.path.join(self.tmp, "ferrow")
        shutil.copytree(DEMO, work)
        shutil.copy(os.path.join(TEMPLATES, "sets.example.json"), os.path.join(work, "sets.json"))
        return work

    def test_init_ends_with_schema(self):
        code, out, _err = in_process("init", "Acme", "--root", self.tmp)
        self.assertEqual(code, 0)
        self.assertTrue(out.splitlines()[-1].startswith("next: brand.py schema sets"), out)

    def test_json_keeps_stdout_one_object(self):
        work = self.drafted()
        code, out, err = in_process("validate", work, "--json")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["ok"], True)
        self.assertEqual(err.splitlines()[-1], f"next: brand.py logos {shlex.quote(work)}")

    def test_error_exit_still_says_next(self):
        missing = os.path.join(self.tmp, "no such folder")
        code, out, err = in_process("build", missing)
        self.assertEqual(code, 2)
        last = out.splitlines()[-1:] + err.splitlines()[-1:]
        self.assertTrue(any(ln.startswith("next: brand.py init") for ln in last), out + err)

    def test_fail_path_still_says_next(self):
        in_process("init", "Acme", "--root", self.tmp)
        code, out, err = in_process("init", "Acme", "--root", self.tmp)  # exists without --force: _fail
        self.assertEqual(code, 1)
        self.assertTrue(out.splitlines()[-1].startswith("next: brand.py schema sets"), out + err)

    def test_fixed_rows(self):
        code, out, err = in_process("schema", "brief")
        self.assertEqual(out.splitlines()[-1], "next: brand.py validate WORK")
        code, out, err = in_process("schema", "--json")
        json.loads(out)
        self.assertEqual(err.splitlines()[-1], "next: brand.py validate WORK")

    def test_next_prints_the_line_once(self):
        work = self.drafted()
        code, out, err = in_process("next", work)
        self.assertEqual(code, 0)
        self.assertEqual(out, f"next: brand.py logos {shlex.quote(work)}\n")
        self.assertEqual(err, "")
        code, out, err = in_process("next", work, "--json")
        self.assertEqual(json.loads(out), {"command": f"logos {shlex.quote(work)}", "read": [], "stop": False,
                                           "why": ""})
        self.assertEqual(err, "")

    def test_next_in_a_clean_interpreter_loads_no_heavy_module_and_survives_ascii(self):
        work = self.drafted()
        code = (f"import json, sys; sys.path.insert(0, {SCRIPTS!r}); import workflow; "
                f"workflow.next_step({work!r}); print(json.dumps(sorted(sys.modules)))")
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([m for m in json.loads(r.stdout) if m.split(".")[0] in HEAVY], [])
        r = subprocess.run([sys.executable, BRAND, "next", os.path.join(self.tmp, "nothing")], capture_output=True,
                           env={**os.environ, "PYTHONIOENCODING": "ascii"}, stdin=subprocess.DEVNULL, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(b"Traceback", r.stderr)
        self.assertTrue(r.stdout.startswith(b"next: brand.py init NAME"), r.stdout)



def resave(path):
    """Write the file again with the same content: only its modification time moves."""
    with open(path, "rb") as fh:
        data = fh.read()
    with open(path, "wb") as fh:
        fh.write(data)


@unittest.skipUnless(BROWSER and HAS_FT, "needs a Chromium-based browser and fontTools")
class NextAfterRealCommands(unittest.TestCase):
    """A command that finishes leaves the record next reads newer than its inputs, also when it skipped the work:
    an input saved again without a change must not keep next on the same row. In process, offline."""

    @classmethod
    def setUpClass(cls):
        _offline()
        cls.tmp = tempfile.mkdtemp(prefix="bi-next-real-")
        code, out, err = in_process("init", "Ferrow", "--sets", "1", "--langs", "en", "--root", cls.tmp)
        assert code == 0, out + err
        cls.base = os.path.join(cls.tmp, "ferrow")
        with open(os.path.join(cls.base, "sets.json"), "w", encoding="utf-8") as fh:
            json.dump(bench_build.offline_draft(1), fh)
        for cmd in ("logos", "build"):
            code, out, err = in_process(cmd, cls.base)
            assert code == 0, f"{cmd}: {out}{err}"

    @classmethod
    def tearDownClass(cls):
        _restore()
        shutil.rmtree(cls.tmp, True)

    def setUp(self):
        self.work = os.path.join(tempfile.mkdtemp(prefix="w-", dir=self.tmp), "ferrow")
        shutil.copytree(self.base, self.work)
        self.W = shlex.quote(self.work)

    def run_ok(self, *argv):
        code, out, err = in_process(*argv)
        self.assertEqual(code, 0, out + err)

    def test_logos_after_a_resaved_draft_moves_past_row_4(self):
        record = os.path.join(self.work, workflow.LOGO_RECORD)
        self.assertTrue(os.path.isfile(record))  # logos noted the marks it drew
        resave(os.path.join(self.work, "sets.json"))
        self.assertNotEqual(workflow.next_step(self.work).command, f"logos {self.W}")  # the same marks: drawn
        os.remove(record)  # a folder from before the record: the mtime alone decides
        self.assertEqual(workflow.next_step(self.work).command, f"logos {self.W}")
        self.run_ok("logos", self.work)
        self.assertTrue(os.path.isfile(record))
        self.assertFalse(workflow.next_step(self.work).command.startswith("logos "))

    def test_build_after_a_resaved_draft_moves_past_row_5(self):
        resave(os.path.join(self.work, "sets.json"))
        self.run_ok("logos", self.work)
        self.assertEqual(workflow.next_step(self.work).command, f"build {self.W}")
        self.run_ok("build", self.work)  # nothing to redraw: the board record is not rewritten
        step = workflow.next_step(self.work)
        self.assertNotEqual(step.command, f"build {self.W}")
        self.assertEqual((step.command, step.stop), ("", True), step)  # row 7: the user picks

    def test_kit_after_a_resaved_identity_moves_past_row_8(self):
        self.run_ok("kit", self.work, "A")
        resave(os.path.join(self.work, "sets", "A", "identity.json"))
        self.assertEqual(workflow.next_step(self.work).command, f"kit {self.W} A")
        self.run_ok("kit", self.work, "A")  # up to date: the manifest is not rewritten
        step = workflow.next_step(self.work)
        self.assertEqual((step.command, step.stop), ("", True), step)
        self.assertEqual(step.why, f"the kit is in {shlex.quote(os.path.join(self.work, 'kit', 'A'))}")

    def test_mix_clears_older_selection(self):
        self.run_ok("kit", self.work, "A", "--only", "tokens")
        self.assertEqual(workflow.read_selection(self.work), "A")
        self.run_ok("mix", self.work, "A:logo", "A:type", "A:palette", "--as", "B")
        self.assertIsNone(workflow.read_selection(self.work))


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
