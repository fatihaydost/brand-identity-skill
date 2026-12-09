"""The command-line contract of brand.py: every command answers --help with exit 0, --json prints one JSON object on
stdout (`ok` matches the exit code where the shape has it), and bad input exits non-zero (with --json, stdout is
still one object: {"ok": false, "error": ...})."""
import argparse
import contextlib
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "skills", "brand-identity", "scripts")
sys.dont_write_bytecode = True
sys.path.insert(0, SCRIPTS)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.append(os.path.join(ROOT, "tools"))

from fake_components import offline as _offline, restore as _restore  # noqa: E402
import bench_build  # noqa: E402
import brand  # noqa: E402
import render_png as rp  # noqa: E402

BROWSER = rp.find_browser()
HAS_FT = importlib.util.find_spec("fontTools") is not None
OK_SHAPES = ("check", "init", "logos", "mix", "site", "critique", "validate")  # the shapes that carry `ok`


def in_process(*argv):
    """brand.main in this process: (exit code, stdout, stderr); SystemExit counts as the exit code."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = brand.main(list(argv))
        except SystemExit as e:
            code = e.code
    return code, out.getvalue(), err.getvalue()


def subcommands():
    ap = brand.build_parser()
    sub = next(a for a in ap._actions if isinstance(a, argparse._SubParsersAction))
    return list(sub.choices)


class Help(unittest.TestCase):
    def test_every_command_answers_help(self):
        cmds = [[c, "--help"] for c in subcommands()] + [["fonts", "audit", "--help"], ["site", "apply", "--help"]]
        self.assertGreaterEqual(len(cmds), 13)
        for argv in cmds:
            with self.subTest(argv=argv):
                code, out, err = in_process(*argv)
                self.assertEqual(code, 0, err)
                self.assertIn("usage:", out)


class JsonRows:
    def check_rows(self, rows):
        for argv, keys in rows:
            with self.subTest(argv=argv):
                code, out, err = in_process(*argv, "--json")
                data = json.loads(out)
                self.assertIsInstance(data, dict)
                for k in keys:
                    self.assertIn(k, data, out)
                if argv[0] in OK_SHAPES:
                    self.assertEqual(data["ok"], code == 0, err)
                else:  # next, schema, fonts, kit keep their own shapes: exit 0 is the only check
                    self.assertEqual(code, 0, err)


class Json(JsonRows, unittest.TestCase):
    def test_commands_without_a_browser(self):
        tmp = tempfile.mkdtemp(prefix="bi-json-")
        self.addCleanup(shutil.rmtree, tmp, True)
        work = os.path.join(tmp, "acme")
        self.check_rows([
            (["init", "Acme", "--root", tmp], ("work", "brief", "draft", "sets", "changes")),
            (["validate", work], ("counts", "problems")),
            (["next", work], ("command", "read", "stop", "why")),
            (["schema"], ("about", "fields", "minimal")),
            (["fonts", "search", "--class", "serif"], ("count", "families", "notes")),
        ])

    def test_init_again_reports_its_changes(self):
        tmp = tempfile.mkdtemp(prefix="bi-json-")
        self.addCleanup(shutil.rmtree, tmp, True)
        in_process("init", "Acme", "--root", tmp, "--sets", "1")
        code, out, _err = in_process("init", "Acme", "--root", tmp, "--sets", "1", "--force", "--state", "logo=none",
                                     "--json")
        data = json.loads(out)
        self.assertEqual((code, data["ok"]), (0, True))
        self.assertEqual(data["changes"], {"A": ["logo new -> none"]})
        self.assertEqual(data["sets"], [os.path.join(tmp, "acme", "sets", "A", "identity.json")])


@unittest.skipUnless(BROWSER and HAS_FT, "needs a Chromium-based browser and fontTools")
class JsonWithBrowser(JsonRows, unittest.TestCase):
    """The rows that render: one offline work folder with two built sets."""

    @classmethod
    def setUpClass(cls):
        _offline()
        cls.tmp = tempfile.mkdtemp(prefix="bi-json-browser-")
        code, out, err = in_process("init", "Ferrow", "--sets", "2", "--langs", "en", "--root", cls.tmp)
        assert code == 0, out + err
        cls.work = os.path.join(cls.tmp, "ferrow")
        with open(os.path.join(cls.work, "sets.json"), "w", encoding="utf-8") as fh:
            json.dump(bench_build.offline_draft(2), fh)
        for cmd in ("logos", "build"):
            code, out, err = in_process(cmd, cls.work)
            assert code == 0, f"{cmd}: {out}{err}"

    @classmethod
    def tearDownClass(cls):
        _restore()
        shutil.rmtree(cls.tmp, True)

    def test_commands_with_a_browser(self):
        mixed = os.path.join(tempfile.mkdtemp(prefix="w-", dir=self.tmp), "ferrow")
        shutil.copytree(self.work, mixed)
        self.check_rows([
            (["check"], ("python", "browser")),
            (["logos", self.work], ("sheet", "sets")),
            (["mix", mixed, "A:logo", "B:palette", "--as", "C"], ("set", "parts", "findings")),
            (["kit", self.work, "A", "--only", "tokens"], ("kit", "findings", "passed")),
            (["site", "apply", self.work, "mock:landing"], ("action", "path", "gates")),
            (["critique", "--palette", os.path.join(self.work, "sets", "A", "palette.json")], ("findings",)),
        ])
        code, out, _err = in_process("check", "--json")
        browser = json.loads(out)["browser"]
        self.assertIn("tried", browser)
        self.assertEqual(browser["tried"][-1], {"browser": browser["browser"], "ok": True, "error": None})
        code, out, _err = in_process("logos", self.work, "--json")
        sets = json.loads(out)["sets"]
        self.assertEqual(sorted(sets), ["A", "B"])
        self.assertEqual(sorted(sets["A"]), ["findings", "gates", "warns"])
        code, out, _err = in_process("site", "apply", self.work, "mock:landing", "--json")
        data = json.loads(out)
        self.assertEqual((data["action"], data["path"]), ("apply", os.path.join(self.work, "site", "apply.json")))


class ExitCodes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bi-exit-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        nope = os.path.join(self.tmp, "nope")
        self.rows = [
            ["build", nope], ["logos", nope], ["kit", nope, "A"], ["mix", nope, "A:logo", "--as", "D"],
            ["validate", nope], ["site", "extract", self.tmp], ["fonts", "audit"],
            ["init", "X", "--sets", "9", "--root", self.tmp], ["kit", self.tmp, "--only", "nope"],
            ["site", "extract"],  # an argparse usage error
        ]

    def test_bad_input_exits_non_zero(self):
        for argv in self.rows:
            with self.subTest(argv=argv):
                code, out, err = in_process(*argv)
                self.assertNotEqual(code, 0, out + err)
                self.assertIn("error", err)
                # without --json nothing new reaches stdout: at most the next: line it always printed
                self.assertNotIn("{", out)
                self.assertTrue(all(ln.startswith("next: ") for ln in out.splitlines()), out)

    def test_bad_input_with_json_prints_one_object(self):
        for argv in self.rows:
            with self.subTest(argv=argv):
                code, out, err = in_process(*argv, "--json")
                self.assertNotEqual(code, 0, out + err)
                data = json.loads(out)
                self.assertIs(data["ok"], False)
                if argv[0] != "validate":  # validate prints its own object (counts, problems)
                    self.assertTrue(data["error"], data)
                    self.assertNotIn("error: ", data["error"])
                self.assertNotIn("next: ", out)

    def test_error_object_carries_the_message(self):
        code, out, _err = in_process("init", "X", "--sets", "9", "--root", self.tmp, "--json")
        self.assertEqual(json.loads(out), {"ok": False, "error": "--sets must be 1..4 (3 is the default; 4 is outside "
                                                                 "the token budget)"})


class NoBytecode(unittest.TestCase):
    def test_a_run_leaves_no_pycache_under_the_skill(self):
        # brand.py sets sys.dont_write_bytecode before it imports a module of the skill; check imports the browser
        # layer, init the drafting modules
        import subprocess
        tmp = tempfile.mkdtemp(prefix="bi-pyc-")
        self.addCleanup(shutil.rmtree, tmp, True)
        skill = os.path.join(tmp, "brand-identity")
        shutil.copytree(os.path.dirname(SCRIPTS), skill, ignore=shutil.ignore_patterns("__pycache__", "evals"))
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONDONTWRITEBYTECODE", "PYTHONPYCACHEPREFIX")}
        env.update(BRAND_IDENTITY_BROWSER="none", XDG_CACHE_HOME=os.path.join(tmp, "cache"))
        for argv in (["check"], ["init", "Ferrow", "--sets", "1", "--langs", "en", "--root", tmp]):
            r = subprocess.run([sys.executable, os.path.join(skill, "scripts", "brand.py"), *argv], cwd=tmp, env=env,
                               capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=120)
            self.assertIn(r.returncode, (0, 1), r.stdout + r.stderr)  # check: 1 with the browser hidden
        left = [d for d, dirs, _f in os.walk(skill) if "__pycache__" in dirs]
        self.assertEqual(left, [])


if __name__ == "__main__":
    unittest.main()
