"""CI path classifier (tools/ci_changes.py): docs-only changes skip heavy platform runs, anything else fails safe to
full code checks."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import ci_changes  # noqa: E402


class PathClassification(unittest.TestCase):
    def test_docs_and_translations_are_docs_only(self):
        docs = [
            "README.md",
            "CHANGELOG.md",
            "LICENSE",
            "THIRD_PARTY_NOTICES.md",
            "TRADEMARKS.md",
            "docs/testing.md",
            "docs/images/hero.jpg",
            "translations/pt-BR/SKILL.md",
            "translations/ko/SKILL.md",
        ]
        self.assertFalse(ci_changes.needs_code_checks(docs))

    def test_skill_code_tests_manifests_and_workflows_require_code_checks(self):
        for path in [
            "skills/brand-identity/SKILL.md",
            "skills/brand-identity/references/logo.md",
            "skills/brand-identity/scripts/brand.py",
            "tests/test_browserlib.py",
            "tools/smoke_test.py",
            ".github/workflows/ci.yml",
            ".claude-plugin/plugin.json",
            "requirements.txt",
            "requirements-ci.lock",
        ]:
            with self.subTest(path=path):
                self.assertTrue(ci_changes.needs_code_checks(["README.md", path]))

    def test_missing_or_empty_paths_fail_safe_to_code_checks(self):
        self.assertTrue(ci_changes.needs_code_checks(None))
        self.assertTrue(ci_changes.needs_code_checks([]))

    def test_windows_separators_are_normalised(self):
        self.assertFalse(ci_changes.needs_code_checks([r"translations\pt-BR\SKILL.md", r"docs\testing.md"]))


class GitIntegration(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bi-ci-changes-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self._git("init", "-b", "main")
        self._git("config", "user.email", "test@example.com")
        self._git("config", "user.name", "Test")
        self._write("README.md", "init\n")
        self._write("skills/brand-identity/SKILL.md", "skill\n")
        self._git("add", ".")
        self._git("commit", "-m", "init")
        self.base = self._git("rev-parse", "HEAD").strip()

    def _git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.tmp, text=True, stderr=subprocess.DEVNULL)

    def _write(self, rel, text):
        p = os.path.join(self.tmp, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(text)

    def test_push_docs_only_commit_sets_code_false(self):
        self._write("translations/pt-BR/SKILL.md", "translated\n")
        self._git("add", ".")
        self._git("commit", "-m", "docs: pt-BR")
        paths = ci_changes.changed_paths("push", before=self.base, cwd=self.tmp)
        self.assertEqual(paths, ["translations/pt-BR/SKILL.md"])
        self.assertFalse(ci_changes.needs_code_checks(paths))

    def test_push_code_commit_sets_code_true(self):
        self._write("skills/brand-identity/SKILL.md", "updated\n")
        self._git("add", ".")
        self._git("commit", "-m", "update skill")
        paths = ci_changes.changed_paths("push", before=self.base, cwd=self.tmp)
        self.assertEqual(paths, ["skills/brand-identity/SKILL.md"])
        self.assertTrue(ci_changes.needs_code_checks(paths))

    def test_pull_request_merge_commit_diffs_first_parent(self):
        self._git("checkout", "-b", "pr-branch")
        self._write("README.md", "updated\n")
        self._git("add", ".")
        self._git("commit", "-m", "docs: readme")
        self._git("checkout", "main")
        self._git("merge", "--no-ff", "pr-branch", "-m", "merge pr")
        paths = ci_changes.changed_paths("pull_request", cwd=self.tmp)
        self.assertEqual(paths, ["README.md"])
        self.assertFalse(ci_changes.needs_code_checks(paths))

    def test_workflow_dispatch_always_runs_code_checks(self):
        self.assertIsNone(ci_changes.changed_paths("workflow_dispatch", before=self.base, cwd=self.tmp))

    def test_unreachable_before_sha_fails_safe(self):
        self.assertIsNone(ci_changes.changed_paths("push", before="0" * 40, cwd=self.tmp))
        self.assertIsNone(ci_changes.changed_paths("push", before="deadbeef" * 5, cwd=self.tmp))

    def test_cli_appends_github_output(self):
        self._write("README.md", "doc change\n")
        self._git("add", ".")
        self._git("commit", "-m", "docs")
        out_file = os.path.join(self.tmp, "github_output.txt")
        with open(out_file, "w", encoding="utf-8") as fh:
            fh.write("existing=1\n")
        r = subprocess.run(
            [sys.executable, os.path.join(ROOT, "tools", "ci_changes.py"),
             "--event", "push", "--before", self.base, "--github-output", out_file],
            cwd=self.tmp, capture_output=True, text=True, check=True,
        )
        self.assertIn("code=false", r.stdout)
        with open(out_file, encoding="utf-8") as fh:
            content = fh.read()
        self.assertIn("existing=1\n", content)
        self.assertIn("code=false\n", content)


if __name__ == "__main__":
    unittest.main()
