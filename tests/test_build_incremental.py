"""`brand.py build --json` render lists over a cold, a no-op and a one-set (`--sets B`) build.

Needs a Chromium-based browser for the card render; skipped when none is installed.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "skills", "brand-identity", "scripts")
sys.path.insert(0, SCRIPTS)
sys.path.append(os.path.join(ROOT, "tools"))

import bench_build  # noqa: E402
import render_png  # noqa: E402

HAS_BROWSER = bool(render_png.find_browser())
BRAND = os.path.join(SCRIPTS, "brand.py")


def run_brand(*args, env=None, cwd=None):
    return subprocess.run([sys.executable, BRAND, *args], cwd=cwd, env=env, capture_output=True, text=True)


def snapshot(root):
    """Relative path -> (st_mtime_ns, st_size) for every file under root."""
    out = {}
    for d, _dirs, files in os.walk(root):
        for name in files:
            p = os.path.join(d, name)
            st = os.stat(p)
            out[os.path.relpath(p, root).replace(os.sep, "/")] = (st.st_mtime_ns, st.st_size)
    return out


@unittest.skipUnless(HAS_BROWSER, "no Chromium-based browser")
class Incremental(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cache = os.path.join(cls.tmp, "xdg-cache")
        os.makedirs(cache)
        cls.env = {**os.environ, "XDG_CACHE_HOME": cache}
        r = run_brand("init", "Ferrow", "--sets", "3", "--langs", "en", "--numbers", env=cls.env, cwd=cls.tmp)
        assert r.returncode == 0, r.stderr
        cls.work = os.path.join(cls.tmp, "brand-identity", "ferrow")
        draft = bench_build.offline_draft(3)
        sets_json = os.path.join(cls.work, "sets.json")
        with open(sets_json, "w", encoding="utf-8") as fh:
            json.dump(draft, fh)
        cls.cold = run_brand("build", cls.work, "--json", env=cls.env)
        cls.snap_cold = snapshot(cls.work)
        cls.noop = run_brand("build", cls.work, "--json", env=cls.env)
        cls.snap_noop = snapshot(cls.work)
        draft["sets"][1]["identity"]["set"]["name"] += " II"
        with open(sets_json, "w", encoding="utf-8") as fh:
            json.dump(draft, fh)
        cls.sets_b = run_brand("build", cls.work, "--sets", "B", "--json", env=cls.env)
        cls.snap_sets_b = snapshot(cls.work)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_json_keeps_set_keys_and_adds_render_lists(self):
        data = json.loads(self.cold.stdout)
        for sid in "ABC":
            self.assertLessEqual({"findings", "defaults"}, set(data[sid]))
        self.assertIsInstance(data["rendered"], list)
        self.assertIsInstance(data["skipped"], list)
        self.assertIn("sets/A/card.png", data["rendered"])
        self.assertIn("board.png", data["rendered"])
        self.assertIn("review.png", data["rendered"])


if __name__ == "__main__":
    unittest.main()
