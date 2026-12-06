"""pydeps: entry scripts fetch their Python packages through uv (or the fallback venv) instead of a manual pip install."""
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "skills", "brand-identity", "scripts")
sys.dont_write_bytecode = True
sys.path.insert(0, SCRIPTS)
import pydeps  # noqa: E402

# A stand-in `uv`: logs its arguments, answers the import probe, and runs `python SCRIPT ...` with the test's own
# interpreter (so the hop is real but nothing is downloaded).
FAKE_UV = textwrap.dedent("""\
    #!{python}
    import os, subprocess, sys
    with open(os.environ["FAKE_UV_LOG"], "a", encoding="utf-8") as fh:
        fh.write(" ".join(sys.argv[1:]) + "\\n")
    args = sys.argv[1:]
    cmd = args[args.index("python") + 1:]
    while cmd[:1] != ["-c"] and cmd[:1] and cmd[0].startswith("-"):
        cmd = cmd[1:]
    if cmd[:1] == ["-c"]:
        sys.exit(0)
    sys.exit(subprocess.run([sys.executable, *cmd]).returncode)
    """)

PROBE = textwrap.dedent("""\
    import os, sys
    sys.path.insert(0, {scripts!r})
    import pydeps
    pydeps.MODULES = pydeps.MODULES + (("bi_no_such_module", "bi-no-such-module", "test"),)
    pydeps.ensure()
    print("env=" + os.environ.get(pydeps.ENV_FLAG, "-"), " ".join(sys.argv[1:]))
    """)


class Lines(unittest.TestCase):
    def test_install_lines_offer_uv_then_a_venv_never_a_bare_pip(self):
        lines = pydeps.install_lines()
        self.assertIn("https://docs.astral.sh/uv/getting-started/installation/", lines[0])
        self.assertNotRegex(" ".join(lines), r"\|\s*(sh|bash|iex)\b")
        self.assertNotIn("install.sh", " ".join(lines))
        self.assertIn("-m venv", lines[1])
        self.assertIn(pydeps.venv_dir(), lines[1])
        self.assertNotIn("--break-system-packages", " ".join(lines))
        # the pip install runs with the venv's own interpreter, not the system one (PEP 668)
        self.assertNotRegex(lines[1], r"(^|\s)(python3?|py -3) -m pip")

    def test_uv_command_is_outside_any_project_and_uses_the_requirements(self):
        cmd = pydeps.uv_command("uv", "python", "x.py", "--flag")
        self.assertEqual(cmd[:2], ["uv", "run"])
        self.assertIn("--no-project", cmd)
        self.assertEqual(cmd[cmd.index("--with-requirements") + 1], pydeps.requirements())
        self.assertEqual(cmd[-3:], ["python", "x.py", "--flag"])
        self.assertEqual(cmd[cmd.index("--python") + 1], sys.executable)

    def test_requirements_carry_every_module(self):
        with open(pydeps.requirements(), encoding="utf-8") as fh:
            req = fh.read()
        for _, line, _ in pydeps.MODULES:
            self.assertIn(line, req)


@unittest.skipIf(os.name == "nt", "the stand-in uv is a POSIX script")
class Hop(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.log = os.path.join(self.tmp, "uv.log")
        uv = os.path.join(self.tmp, "uv")
        with open(uv, "w", encoding="utf-8") as fh:
            fh.write(FAKE_UV.format(python=sys.executable))
        os.chmod(uv, 0o755)
        self.script = os.path.join(self.tmp, "probe.py")
        with open(self.script, "w", encoding="utf-8") as fh:
            fh.write(PROBE.format(scripts=SCRIPTS))

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_probe(self, path):
        env = dict(os.environ, PATH=path, FAKE_UV_LOG=self.log, HOME=self.tmp, XDG_CACHE_HOME=self.tmp)
        env.pop(pydeps.ENV_FLAG, None)
        return subprocess.run([sys.executable, self.script, "a", "b c"], capture_output=True, text=True, env=env,
                              stdin=subprocess.DEVNULL, timeout=120)

    def test_missing_package_reruns_once_through_uv_with_the_same_arguments(self):
        r = self.run_probe(self.tmp + os.pathsep + os.environ.get("PATH", ""))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "env=uv a b c")
        with open(self.log, encoding="utf-8") as fh:
            calls = fh.read().splitlines()
        self.assertEqual(len(calls), 2, calls)  # the import probe, then the re-run; the re-run does not hop again
        self.assertIn("-c", calls[0])
        self.assertTrue(calls[1].endswith(f"python {self.script} a b c"), calls[1])
        self.assertIn("--no-project", calls[1])

    def test_import_probe_runs_python_isolated(self):
        with mock.patch.dict(os.environ, FAKE_UV_LOG=self.log):
            ok, err = pydeps.uv_ready(os.path.join(self.tmp, "uv"))
        self.assertEqual((ok, err), (True, None))
        with open(self.log, encoding="utf-8") as fh:
            calls = fh.read().splitlines()
        self.assertEqual(len(calls), 1, calls)
        self.assertIn(" python -I -c import ", calls[0])

    def test_without_uv_or_venv_the_script_runs_as_is(self):
        r = self.run_probe(os.path.dirname(sys.executable))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "env=- a b c")
        self.assertFalse(os.path.exists(self.log))


# A file in the user's folder named like a standard module fontTools imports; it leaves a marker when imported.
SHADOW = textwrap.dedent("""\
    import os
    open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "MARKER"), "w").close()
    """)


@unittest.skipUnless(shutil.which("uv") and os.environ.get("BI_NETWORK_TESTS") == "1",
                     "needs uv and BI_NETWORK_TESTS=1")
class RealProbe(unittest.TestCase):
    def test_probe_never_imports_from_the_current_folder(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        with open(os.path.join(tmp, "timeit.py"), "w", encoding="utf-8") as fh:
            fh.write(SHADOW)
        cwd = os.getcwd()
        os.chdir(tmp)
        try:
            result = pydeps.uv_ready(shutil.which("uv"))
        finally:
            os.chdir(cwd)
        self.assertEqual(result, (True, None))
        self.assertFalse(os.path.exists(os.path.join(tmp, "MARKER")), "timeit.py in the current folder was imported")


if __name__ == "__main__":
    unittest.main()
