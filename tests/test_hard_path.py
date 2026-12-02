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


class Check(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        base = os.path.join(self.tmp, "base")
        os.makedirs(base)
        self.env = hard_path.prepare(base, fake_repo(self.tmp))

    def run_check(self, cwd, env):
        full = {k: v for k, v in os.environ.items() if k not in ("TMP", "TEMP", "TMPDIR", "XDG_CACHE_HOME")}
        full.update(env)
        full["PYTHONUTF8"] = "1"
        return subprocess.run([sys.executable, os.path.join(TOOLS, "hard_path.py"), "--check"], cwd=cwd, env=full,
                              capture_output=True, encoding="utf-8")

    def test_passes_on_the_hard_path(self):
        env = {k: self.env[k] for k in ("TMP", "TEMP", "TMPDIR", "XDG_CACHE_HOME")}
        r = self.run_check(self.env["BI_HARD_ROOT"], env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        lines = r.stdout.splitlines()
        self.assertEqual(len(lines), 3, r.stdout)
        self.assertEqual(os.path.realpath(lines[0]), os.path.realpath(self.env["BI_HARD_ROOT"]))
        self.assertEqual(os.path.realpath(lines[1]), os.path.realpath(self.env["TMP"]))
        self.assertEqual(lines[2], self.env["XDG_CACHE_HOME"])

    def test_fails_without_the_cache_folder(self):
        env = {k: self.env[k] for k in ("TMP", "TEMP", "TMPDIR")}
        r = self.run_check(self.env["BI_HARD_ROOT"], env)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("not on the hard path", r.stderr)

    def test_plain_paths_fail(self):
        hard = self.env["BI_HARD_ROOT"]
        self.assertEqual(hard_path.not_hard([hard, os.path.join("plain", "path"), hard]),
                         [os.path.join("plain", "path")])
        self.assertEqual(hard_path.not_hard([hard, "with space", "ç"]), ["with space", "ç"])
        self.assertEqual(hard_path.not_hard([hard, self.env["TMP"], self.env["XDG_CACHE_HOME"]]), [])


class BaseInsideRepo(unittest.TestCase):
    def test_refuses_base_inside_repo(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        repo = fake_repo(tmp.name)
        for base in (repo, os.path.join(repo, "sub")):
            with self.subTest(base=base):
                r = subprocess.run([sys.executable, os.path.join(TOOLS, "hard_path.py"), "--base", base,
                                    "--repo", repo], capture_output=True, encoding="utf-8",
                                   env={**os.environ, "PYTHONUTF8": "1"})
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertIn("inside the repo", r.stderr)
                self.assertFalse(os.path.exists(os.path.join(repo, hard_path.HARD_DIR)))
                self.assertFalse(os.path.exists(os.path.join(repo, "sub")))

    def test_sibling_with_repo_prefix_is_allowed(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        repo = fake_repo(tmp.name)
        base = repo + "-base"
        os.makedirs(base)
        r = subprocess.run([sys.executable, os.path.join(TOOLS, "hard_path.py"), "--base", base, "--repo", repo],
                           capture_output=True, encoding="utf-8", env={**os.environ, "PYTHONUTF8": "1"})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
