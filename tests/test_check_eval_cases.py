"""tools/check_eval_cases.py: the skill-creator eval case folders keep the layout the runners read."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EVALS = os.path.join(ROOT, "skills", "brand-identity", "evals")
SCRIPT = os.path.join(ROOT, "tools", "check_eval_cases.py")
sys.path.insert(0, os.path.join(ROOT, "tools"))
import check_eval_cases as cec  # noqa: E402

CASES = ("negative-css-bug", "create-site-keep-logo")


def edit(path, old, new):
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    assert old in text, (path, old)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text.replace(old, new, 1))


def add_name_setting(evals):
    edit(os.path.join(evals, "negative-css-bug", "prompt.md"), "---\ntags:", "---\nname: x\ntags:")


def drop_schema_version(evals):
    edit(os.path.join(evals, "negative-css-bug", "case.yaml"), 'schema_version: "1.1"\n', "")


def empty_expected_outcome(evals):
    path = os.path.join(evals, "negative-css-bug", "case.yaml")
    with open(path, encoding="utf-8") as fh:
        head = fh.read().split("expected_outcome:", 1)[0]
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(head + "expected_outcome:\n")


def drop_llm_focus(evals):
    edit(os.path.join(evals, "create-site-keep-logo", "graders", "checkpoint-message.md"), "focus: trace\n", "")


def drop_scaffold_script(evals):
    os.remove(os.path.join(evals, "create-site-keep-logo", "place-files.sh"))


def bad_case_name(evals):
    os.rename(os.path.join(evals, "negative-css-bug"), os.path.join(evals, "Bad_Name"))


class CheckEvalCases(unittest.TestCase):
    def copy_cases(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        for case in CASES:
            shutil.copytree(os.path.join(EVALS, case), os.path.join(tmp, case))
        return tmp

    def test_shipped_evals_pass(self):
        self.assertEqual(cec.check(EVALS), [])

    @unittest.skipIf(os.name == "nt", "the scaffold scripts are bash")
    def test_shipped_scaffolds_place_their_files(self):
        self.assertEqual(cec.check(EVALS, scaffold=True), [])

    def test_reports_each_rule(self):
        for corrupt, needle in (
            (add_name_setting, "unknown settings"),
            (drop_schema_version, "case.yaml"),
            (empty_expected_outcome, "expected_outcome"),
            (drop_llm_focus, "llm block"),
            (drop_scaffold_script, "scaffold"),
            (bad_case_name, "case name"),
        ):
            with self.subTest(corrupt.__name__):
                evals = self.copy_cases()
                self.assertEqual(cec.check(evals), [])
                corrupt(evals)
                problems = cec.check(evals)
                self.assertEqual(sum(needle in line for line in problems), 1, problems)

    def test_cli_exit_codes(self):
        clean = subprocess.run([sys.executable, SCRIPT, EVALS], capture_output=True, text=True)
        self.assertEqual(clean.returncode, 0, clean.stdout + clean.stderr)
        self.assertIn("12 cases ok", clean.stdout)
        evals = self.copy_cases()
        drop_schema_version(evals)
        broken = subprocess.run([sys.executable, SCRIPT, evals], capture_output=True, text=True)
        self.assertEqual(broken.returncode, 1, broken.stdout + broken.stderr)
        self.assertIn("case.yaml", broken.stdout)


if __name__ == "__main__":
    unittest.main()
