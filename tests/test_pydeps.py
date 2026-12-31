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
        sys.exit(1 if os.environ.get("FAKE_UV_PROBE_FAILS") else 0)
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

# brand.py as its own entry point, with one package that cannot be found, so pydeps sees "missing" and may hop.
BRAND_RUNNER = textwrap.dedent("""\
    import runpy, sys
    sys.path.insert(0, {scripts!r})
    import pydeps
    pydeps.MODULES = pydeps.MODULES + (("bi_no_such_module", "bi-no-such-module", "test"),)
    sys.argv[0] = {brand!r}
    runpy.run_path({brand!r}, run_name="__main__")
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
        self.assertIn("--no-config", cmd)
        self.assertIn("--no-project", cmd)
        self.assertEqual(cmd[cmd.index("--with-requirements") + 1], pydeps.requirements())
        self.assertEqual(cmd[-3:], ["python", "x.py", "--flag"])
        self.assertEqual(cmd[cmd.index("--python") + 1], sys.executable)

    def test_ready_marker_changes_with_python_version(self):
        with mock.patch.object(pydeps.sys, "version_info", (3, 13, 0)):
            m313 = pydeps.ready_marker()
        with mock.patch.object(pydeps.sys, "version_info", (3, 14, 0)):
            m314 = pydeps.ready_marker()
        self.assertIsNotNone(m313)
        self.assertNotEqual(m313, m314)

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


class Light(unittest.TestCase):
    def test_commands_that_need_no_packages(self):
        for argv in ([], ["--help"], ["build", "--help"], ["fonts", "audit", "-h"], ["init", "X"], ["next", "w"],
                     ["schema", "sets"], ["validate", "w"], ["fonts", "search", "--class", "sans"]):
            with self.subTest(argv=argv):
                self.assertFalse(pydeps.needs_packages(argv))

    def test_commands_that_need_packages(self):
        for argv in (["build", "w"], ["logos", "w"], ["kit", "w", "A"], ["fonts", "audit", "Inter"], ["check"],
                     ["mix", "w", "A:logo", "--as", "D"], ["site", "extract", "w", "u"], ["critique"]):
            with self.subTest(argv=argv):
                self.assertTrue(pydeps.needs_packages(argv))


@unittest.skipIf(os.name == "nt", "the stand-in uv is a POSIX script")
class BrandHop(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.log = os.path.join(self.tmp, "uv.log")
        uv = os.path.join(self.tmp, "uv")
        with open(uv, "w", encoding="utf-8") as fh:
            fh.write(FAKE_UV.format(python=sys.executable))
        os.chmod(uv, 0o755)
        self.runner = os.path.join(self.tmp, "run_brand.py")
        with open(self.runner, "w", encoding="utf-8") as fh:
            fh.write(BRAND_RUNNER.format(scripts=SCRIPTS, brand=os.path.join(SCRIPTS, "brand.py")))
        self.cache = os.path.join(self.tmp, "cache")
        self.work = os.path.join(self.tmp, "no-such-work")

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def brand(self, *args, probe_fails=False):
        env = dict(os.environ, PATH=self.tmp + os.pathsep + os.environ.get("PATH", ""), FAKE_UV_LOG=self.log,
                   XDG_CACHE_HOME=self.cache)
        env.pop(pydeps.ENV_FLAG, None)
        env.pop("FAKE_UV_PROBE_FAILS", None)
        if probe_fails:
            env["FAKE_UV_PROBE_FAILS"] = "1"
        return subprocess.run([sys.executable, self.runner, *args], capture_output=True, text=True, env=env,
                              stdin=subprocess.DEVNULL, timeout=300)

    def calls(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log, encoding="utf-8") as fh:
            calls = fh.read().splitlines()
        os.remove(self.log)
        return calls

    def markers(self):
        d = os.path.join(self.cache, "brand-identity")
        return [n for n in os.listdir(d) if n.startswith("uv-ready-")] if os.path.isdir(d) else []

    def test_light_commands_never_call_uv(self):
        r = self.brand("init", "X", "--root", os.path.join(self.tmp, "root"))
        self.assertEqual(r.returncode, 0, r.stderr)
        r = self.brand("--help")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.calls(), [])

    def test_build_probes_once_then_runs_straight_through_uv(self):
        self.brand("build", self.work)
        first = self.calls()
        self.assertEqual(len(first), 2, first)  # probe, then the run
        self.assertIn("-c", first[0])
        self.brand("build", self.work)
        second = self.calls()
        self.assertEqual(len(second), 1, second)  # the ready marker skips the probe
        self.assertIn(f"brand.py build {self.work}", second[0])

    def test_check_ignores_the_marker_and_a_failed_probe_removes_it(self):
        self.brand("build", self.work)
        self.calls()
        self.assertEqual(len(self.markers()), 1)
        self.brand("check", probe_fails=True)
        check = self.calls()
        self.assertEqual(len(check), 1, check)
        self.assertIn("-c", check[0])  # check probes even with the marker present
        self.assertEqual(self.markers(), [])
        self.brand("build", self.work)
        again = self.calls()
        self.assertEqual(len(again), 2, again)  # marker gone: the next heavy command probes again
        self.assertIn("-c", again[0])

    def test_every_probe_through_uv_runs_python_isolated(self):
        self.brand("build", self.work)
        build = self.calls()
        self.brand("check")
        check = self.calls()
        for probe in (build[0], check[0]):
            self.assertIn(" python -I -c import ", probe)


# A file in the user's folder named like a standard module fontTools imports; when imported it leaves a marker and
# ends the interpreter, so a probe that is not isolated both shows the import and fails.
SHADOW = textwrap.dedent("""\
    import os
    open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "MARKER"), "w").close()
    raise SystemExit(3)
    """)


@unittest.skipUnless(shutil.which("uv") and os.environ.get("BI_NETWORK_TESTS") == "1",
                     "needs uv and BI_NETWORK_TESTS=1")
class RealProbe(unittest.TestCase):
    def test_probe_never_imports_from_the_current_folder(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        with open(os.path.join(tmp, "timeit.py"), "w", encoding="utf-8") as fh:
            fh.write(SHADOW)
        cache = os.path.join(tmp, "cache")
        cwd = os.getcwd()
        os.chdir(tmp)
        try:
            # the probe as ensure() runs it: uv_ready, then the ready marker follows its answer
            with mock.patch.object(pydeps, "cache_dir", return_value=cache):
                result = pydeps.uv_ready(shutil.which("uv"))
                pydeps._mark_ready(result[0])
                marker = pydeps.ready_marker()
        finally:
            os.chdir(cwd)
        self.assertFalse(os.path.exists(os.path.join(tmp, "MARKER")), "timeit.py in the current folder was imported")
        self.assertEqual(os.path.exists(marker), result[0], "a failed probe must not leave a ready marker")
        self.assertEqual(result, (True, None))

if __name__ == "__main__":
    unittest.main()
