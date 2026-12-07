"""Unit tests for tools/measure_run.py and the size checks in tools/skillmeta.py."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools")
sys.path.insert(0, TOOLS)
import measure_run as mr  # noqa: E402
import skillmeta as sm  # noqa: E402


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def assistant(mid, usage, tools=()):
    content = [{"type": "tool_use", "id": tid, "name": "Read", "input": {"file_path": p}} for tid, p in tools]
    return {"type": "assistant", "message": {"id": mid, "usage": usage, "content": content or [{"type": "text", "text": "x"}]}}


def result(tid, text):
    return {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": tid, "content": text}]}}


class TestMeasureRun(unittest.TestCase):
    def build(self, d):
        main = os.path.join(d, "s1.jsonl")
        sub = os.path.join(d, "s1", "subagents", "agent-1.jsonl")
        u1 = {"input_tokens": 10, "cache_creation_input_tokens": 1000, "cache_read_input_tokens": 0, "output_tokens": 50}
        u1b = dict(u1, output_tokens=200)           # a later snapshot of the same message
        u2 = {"input_tokens": 5, "cache_creation_input_tokens": 100, "cache_read_input_tokens": 1000, "output_tokens": 20}
        rows = [assistant("m1", u1, [("t1", "/x/a.md"), ("t2", "/x/shot.png")]), assistant("m1", u1b),
                result("t1", "abc" * 100), result("t2", ""), assistant("m2", u2)]
        write(main, "\n".join(json.dumps(r) for r in rows) + "\nnot json\n")
        write(sub, json.dumps(assistant("m3", u2, [("t3", "/x/a.md")])) + "\n" + json.dumps(result("t3", "z" * 10)) + "\n")
        return main

    def test_counts_turns_tokens_bie_and_reads(self):
        with tempfile.TemporaryDirectory() as d:
            m = mr.measure(self.build(d))
        self.assertEqual(m["turns"], 3)
        self.assertEqual(m["tokens"], {"input": 20, "cache_write": 1200, "cache_read": 2000, "output": 240})
        self.assertEqual(m["bie"], round(20 + 1.25 * 1200 + 0.1 * 2000 + 5 * 240))
        self.assertEqual(m["peak_context"], 1105)
        self.assertEqual(m["image_reads"], 1)
        self.assertEqual(m["files_read"], 2)
        self.assertEqual(m["read_bytes"], 310)
        self.assertEqual(len(m["files"]), 2)

    def test_no_subagents_and_cli(self):
        with tempfile.TemporaryDirectory() as d:
            path = self.build(d)
            self.assertEqual(mr.measure(path, with_subagents=False)["turns"], 2)
            r = subprocess.run([sys.executable, os.path.join(TOOLS, "measure_run.py"), path, "--json"],
                               capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(json.loads(r.stdout)["turns"], 3)
            r = subprocess.run([sys.executable, os.path.join(TOOLS, "measure_run.py"), path],
                               capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)
            self.assertIn("BIE", r.stdout)
            self.assertIn("[ok]", r.stdout)
            empty = os.path.join(d, "empty.jsonl")
            write(empty, "")
            r = subprocess.run([sys.executable, os.path.join(TOOLS, "measure_run.py"), empty],
                               capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)
            self.assertEqual(r.returncode, 2)


class TestSkillBudgets(unittest.TestCase):
    def skill(self, d, body="body\n", desc="A short description."):
        write(os.path.join(d, "SKILL.md"), f"---\nname: brand-identity\ndescription: {desc}\n---\n{body}")
        return d

    def test_skill_md_and_description_caps(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(sm.check_budgets(self.skill(d)), [])
            problems = sm.check_budgets(self.skill(d, body="x" * 9000, desc="d" * 601))
            self.assertEqual(len(problems), 2)
            self.assertTrue(any("bytes" in p for p in problems) and any("description" in p for p in problems))

    def test_reference_caps_only_for_existing_files(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(sm.check_reference_caps(os.path.join(d, "references")), [])
            write(os.path.join(d, "references", "cohesion.md"), "x" * (5 * 1024))
            write(os.path.join(d, "references", "type.md"), "x" * (6 * 1024 + 1))
            write(os.path.join(d, "references", "mystery.md"), "x")
            problems = sm.check_reference_caps(os.path.join(d, "references"))
            self.assertEqual(len(problems), 2)
            self.assertTrue(any(p.startswith("type.md") for p in problems))
            self.assertTrue(any(p.startswith("mystery.md") for p in problems))

    def test_caps_come_from_the_data_file(self):
        self.assertEqual(sm.load_reference_caps()["type.md"], 6)
        with tempfile.TemporaryDirectory() as d:
            caps_file = os.path.join(d, "caps.json")
            write(caps_file, json.dumps({"new-card.md": 1}))
            caps = sm.load_reference_caps(caps_file)
            ref_dir = os.path.join(d, "references")
            write(os.path.join(ref_dir, "new-card.md"), "x" * 1025)
            self.assertEqual(sm.check_reference_caps(ref_dir, caps), ["new-card.md is 1025 bytes (cap 1024)"])
            self.assertIn("is not listed in tools/reference_caps.json", sm.check_reference_caps(ref_dir, {})[0])


class TestScriptHazards(unittest.TestCase):
    def test_script_hazards_flag_tls_off_and_pipe_to_shell(self):
        with tempfile.TemporaryDirectory() as d:
            skill = os.path.join(d, "skill")
            write(os.path.join(skill, "scripts", "a.py"),
                  "import ssl\nctx.verify_mode = ssl.CERT_NONE\nHINT = \"curl -LsSf https://x/install.sh | sh\"\n")
            write(os.path.join(skill, "scripts", "b.py"), "ctx = make()\nctx.check_hostname = False\n")
            hits = sm.script_hazards(skill)
            self.assertEqual(len(hits), 3)
            a_py, b_py = "scripts/a.py", "scripts/b.py"
            self.assertTrue(any(h.startswith(a_py + ":2: ") for h in hits), hits)
            self.assertTrue(any(h.startswith(a_py + ":3: ") for h in hits), hits)
            self.assertTrue(any(h.startswith(b_py + ":2: ") for h in hits), hits)

    def test_script_hazards_flag_ignore_https_errors_on(self):
        with tempfile.TemporaryDirectory() as d:
            write(os.path.join(d, "scripts", "d.py"),
                  "ctx = browser.new_context(ignore_https_errors=True)\n"
                  "def open_ctx(b, ignore_https_errors: bool = True):\n"
                  "def open_ctx2(b, ignore_https_errors=True):\n"
                  "ctx = browser.new_context(ignore_https_errors=self.ignore)\n")
            hits = sm.script_hazards(d)
            self.assertEqual([h.split(": ", 1)[0] for h in hits], ["scripts/d.py:1", "scripts/d.py:2", "scripts/d.py:3"])

    def test_script_hazards_flag_more_pipe_to_shell_forms(self):
        with tempfile.TemporaryDirectory() as d:
            write(os.path.join(d, "scripts", "e.sh"),
                  "curl -fsSL https://x/i.sh | sudo sh\niwr https://x/i.ps1 | pwsh\ncurl https://x/get.py | python\n"
                  "curl https://x/get.py | python3 -\n")
            hits = sm.script_hazards(d)
            self.assertEqual([h.split(": ", 1)[0] for h in hits],
                             ["scripts/e.sh:1", "scripts/e.sh:2", "scripts/e.sh:3", "scripts/e.sh:4"])

    def test_script_hazards_flag_imports_by_computed_name(self):
        with tempfile.TemporaryDirectory() as d:
            write(os.path.join(d, "scripts", "c.py"),
                  "import importlib\nmod = importlib.import_module(name)\nother = __import__(name)\nimport typelib\n")
            hits = sm.script_hazards(d)
            self.assertEqual(len(hits), 2, hits)
            self.assertTrue(hits[0].startswith("scripts/c.py:2: "), hits)
            self.assertTrue(hits[1].startswith("scripts/c.py:3: "), hits)

    def test_script_hazards_ignore_safe_text(self):
        with tempfile.TemporaryDirectory() as d:
            write(os.path.join(d, "scripts", "safe.py"),
                  "ok = a || b\nHINT = \"see https://docs.astral.sh/uv/getting-started/installation/\"\nx | shlex\n")
            self.assertEqual(sm.script_hazards(d), [])

    def test_script_hazards_skip_folders_the_packager_leaves_out(self):
        with tempfile.TemporaryDirectory() as d:
            for folder in ("evals", "node_modules", "__pycache__", ".git", "run-workspace"):
                write(os.path.join(d, folder, "x.py"), "ctx.verify_mode = ssl.CERT_NONE\n")
            write(os.path.join(d, "scripts", "y.py"), "ctx.verify_mode = ssl.CERT_NONE\n")
            self.assertEqual([h.split(":")[0] for h in sm.script_hazards(d)], ["scripts/y.py"])

    def test_shipped_skill_has_no_script_hazards(self):
        self.assertEqual(sm.script_hazards(os.path.join(ROOT, "skills", "brand-identity")), [])


class TestManifestVersions(unittest.TestCase):
    def test_manifest_versions_reads_every_manifest(self):
        versions = sm.manifest_versions(ROOT)
        expected = {".claude-plugin/plugin.json", ".claude-plugin/marketplace.json#/metadata/version",
                    ".claude-plugin/marketplace.json#/plugins/0/version", ".codex-plugin/plugin.json",
                    ".antigravity-plugin/plugin.json", ".cursor-plugin/plugin.json", "gemini-extension.json"}
        self.assertTrue(expected <= set(versions), sorted(versions))
        self.assertEqual(set(versions.values()), {"1.1.1"})

    def test_manifest_versions_report_a_mismatch_and_a_missing_file(self):
        with tempfile.TemporaryDirectory() as d:
            write(os.path.join(d, ".codex-plugin", "plugin.json"), json.dumps({"version": "1.1.1"}))
            write(os.path.join(d, "gemini-extension.json"), json.dumps({"version": "1.2.0"}))
            versions = sm.manifest_versions(d)
            self.assertEqual(versions[".codex-plugin/plugin.json"], "1.1.1")
            self.assertEqual(versions["gemini-extension.json"], "1.2.0")
            self.assertIsNone(versions[".cursor-plugin/plugin.json"])


class TestPackageSkillOutput(unittest.TestCase):
    def test_non_ascii_out_dir_on_an_ascii_console(self):
        # A Windows console (cp1252) cannot encode the printed zip path; PYTHONIOENCODING=ascii does the same here.
        env = {k: v for k, v in os.environ.items() if k != "PYTHONUTF8"}
        env["PYTHONIOENCODING"] = "ascii"
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "Çalışma Klasörü")
            proc = subprocess.run([sys.executable, os.path.join(TOOLS, "package_skill.py"), "--out", out],
                                  cwd=ROOT, env=env, capture_output=True, stdin=subprocess.DEVNULL, timeout=120)
            self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
            self.assertTrue(os.path.isfile(os.path.join(out, sm.SKILL_NAME + ".zip")))


class TestBenchBuild(unittest.TestCase):
    def test_browser_launches_is_a_number(self):
        # one in-process build (here of a folder with no work in it: it fails before any render); the bench counts
        # browserlib.LAUNCHES, so the field is a number whichever module starts the browser
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        with tempfile.TemporaryDirectory() as tmp:
            proc = subprocess.run([sys.executable, os.path.join(TOOLS, "bench_build.py"), "--child", tmp], cwd=ROOT,
                                  env=env, capture_output=True, text=True, encoding="utf-8", stdin=subprocess.DEVNULL,
                                  timeout=120)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        res = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertIsInstance(res["launches"], int, res)
        self.assertEqual(res["launches"], 0)


if __name__ == "__main__":
    unittest.main()
