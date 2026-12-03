"""tests/tls_server.py: how the helper calls openssl (no real server is started here)."""
import os
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tls_server  # noqa: E402


class OpensslCall(unittest.TestCase):
    def run_failing(self, stderr=b"req: cannot open key.pem\n"):
        err = subprocess.CalledProcessError(1, ["openssl"], output=b"", stderr=stderr)
        with mock.patch.object(tls_server.subprocess, "run", side_effect=err) as run:
            with self.assertRaises(Exception) as cm:
                tls_server._TlsServer(None)
        return run, cm.exception

    def test_runs_in_server_dir_with_relative_file_names(self):
        # Windows openssl gets argv through the ANSI code page, so a non-ASCII temp dir in an argument breaks it.
        run, _ = self.run_failing()
        args, kwargs = run.call_args
        argv, cwd = args[0], kwargs.get("cwd")
        self.assertIsNotNone(cwd)
        self.assertTrue(os.path.basename(cwd).startswith("bi-tls-"), cwd)
        self.assertEqual(argv[argv.index("-keyout") + 1], "key.pem")
        self.assertEqual(argv[argv.index("-out") + 1], "cert.pem")
        for a in argv:
            self.assertNotIn(cwd, a)
            self.assertNotIn(os.path.dirname(cwd), a)
        self.assertFalse(os.path.exists(cwd), "the temp dir is removed when openssl fails")

    def test_failure_message_carries_openssl_stderr(self):
        _, exc = self.run_failing()
        self.assertIn("cannot open key.pem", str(exc))

    def test_failure_message_keeps_stderr_small(self):
        _, exc = self.run_failing(stderr=b"x" * 100_000 + b"TAIL")
        self.assertIn("TAIL", str(exc))
        self.assertLess(len(str(exc)), 3000)


if __name__ == "__main__":
    unittest.main()
