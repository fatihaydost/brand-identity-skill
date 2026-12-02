"""tools/hard_path.py: copy the repo to a path with spaces and non-ASCII characters for the platform run."""
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools")
sys.path.insert(0, TOOLS)
import hard_path  # noqa: E402

KEYS = ("BI_HARD_ROOT", "TMP", "TEMP", "TMPDIR", "XDG_CACHE_HOME")


def fake_repo(parent):
    repo = os.path.join(parent, "repo")
    os.makedirs(os.path.join(repo, ".git"))
    os.makedirs(os.path.join(repo, "__pycache__"))
    with open(os.path.join(repo, "SKILL.md"), "w", encoding="utf-8") as f:
        f.write("# skill\n")
    with open(os.path.join(repo, ".git", "HEAD"), "w", encoding="utf-8") as f:
        f.write("ref: refs/heads/main\n")
    with open(os.path.join(repo, "__pycache__", "x.pyc"), "wb") as f:
        f.write(b"\0")
    return repo


class Prepare(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.repo = fake_repo(self.tmp)
        self.base = os.path.join(self.tmp, "base")
        os.makedirs(self.base)

    def test_paths_have_space_and_non_ascii(self):
        env = hard_path.prepare(self.base, self.repo)
        self.assertEqual(sorted(env), sorted(KEYS))
        for key, p in env.items():
            with self.subTest(key=key):
                self.assertIn(" ", p)
                self.assertTrue(any(ord(c) > 127 for c in p), p)
                self.assertTrue(os.path.isabs(p), p)

    def test_copy_skips_git_and_caches(self):
        root = hard_path.prepare(self.base, self.repo)["BI_HARD_ROOT"]
        self.assertTrue(os.path.isfile(os.path.join(root, "SKILL.md")))
        self.assertFalse(os.path.exists(os.path.join(root, ".git")))
        self.assertFalse(os.path.exists(os.path.join(root, "__pycache__")))

    def test_dirs_exist(self):
        env = hard_path.prepare(self.base, self.repo)
        for key in ("TMP", "TEMP", "TMPDIR", "XDG_CACHE_HOME"):
            with self.subTest(key=key):
                self.assertTrue(os.path.isdir(env[key]), env[key])
        self.assertTrue(env["TMP"] == env["TEMP"] == env["TMPDIR"])

    def test_rerun_replaces_copy(self):
        root = hard_path.prepare(self.base, self.repo)["BI_HARD_ROOT"]
        leftover = os.path.join(root, "leftover.txt")
        with open(leftover, "w", encoding="utf-8") as f:
            f.write("old\n")
        self.assertEqual(hard_path.prepare(self.base, self.repo)["BI_HARD_ROOT"], root)
        self.assertFalse(os.path.exists(leftover))
        self.assertTrue(os.path.isfile(os.path.join(root, "SKILL.md")))

    def test_cli_appends_github_env(self):
        github_env = os.path.join(self.tmp, "github_env")
        with open(github_env, "w", encoding="utf-8") as f:
            f.write("EARLIER=1\n")
        subprocess.run([sys.executable, os.path.join(TOOLS, "hard_path.py"), "--base", self.base,
                        "--repo", self.repo, "--github-env", github_env], check=True, capture_output=True)
        with open(github_env, encoding="utf-8") as f:
            lines = f.read().splitlines()
        self.assertEqual(lines[0], "EARLIER=1")
        pairs = dict(line.split("=", 1) for line in lines)
        self.assertEqual(sorted(pairs), sorted(KEYS + ("EARLIER",)))
        expected = hard_path.prepare(self.base, self.repo)
        self.assertEqual(pairs["BI_HARD_ROOT"], expected["BI_HARD_ROOT"])


if __name__ == "__main__":
    unittest.main()
