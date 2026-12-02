"""Shared test helper (not a test module): a local HTTPS server with a throwaway self-signed certificate.

Clients that verify TLS reject it, which is the point: tests use it to check what the tools do on a certificate error.
A client told to trust `<dir>/cert.pem` (SSL_CERT_FILE) accepts it for 127.0.0.1.
"""
import os
import shutil
import socketserver
import ssl
import subprocess
import tempfile
import threading
import unittest

needs_openssl = unittest.skipUnless(shutil.which("openssl"), "openssl not found")

HANDSHAKE_TIMEOUT = 10
STDERR_TAIL = 2000  # characters of openssl's stderr kept in the error message


class _ThreadedTlsServer(socketserver.ThreadingTCPServer):
    """Accepts plain TCP and does the TLS handshake in the connection's own thread, so a client that never
    finishes the handshake cannot block the accept loop."""
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, addr, handler, ctx):
        self.ctx = ctx
        super().__init__(addr, handler)

    def finish_request(self, request, client_address):
        request.settimeout(HANDSHAKE_TIMEOUT)
        try:
            tls = self.ctx.wrap_socket(request, server_side=True)
        except (ssl.SSLError, OSError):
            return  # the client rejected the certificate or went away: expected in these tests
        try:
            tls.settimeout(None)
            self.RequestHandlerClass(tls, client_address, self)
        except (ssl.SSLError, OSError):
            pass
        finally:
            tls.close()


class _TlsServer:
    def __init__(self, handler):
        self.dir = tempfile.mkdtemp(prefix="bi-tls-")
        cert, key = os.path.join(self.dir, "cert.pem"), os.path.join(self.dir, "key.pem")
        # Relative names in the temp dir: Windows openssl gets argv through the ANSI code page, which cannot hold
        # every character of a non-ASCII temp path.
        try:
            subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", "key.pem",
                            "-out", "cert.pem", "-days", "2", "-subj", "/CN=127.0.0.1",
                            "-addext", "subjectAltName=IP:127.0.0.1"],
                           check=True, capture_output=True, cwd=self.dir)
        except subprocess.CalledProcessError as e:
            shutil.rmtree(self.dir, ignore_errors=True)
            stderr = (e.stderr or b"").decode("utf-8", "replace").strip()[-STDERR_TAIL:]
            raise RuntimeError(f"openssl req failed with exit status {e.returncode}: {stderr}") from e
        except BaseException:
            shutil.rmtree(self.dir, ignore_errors=True)
            raise
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cert, key)
        self.srv = _ThreadedTlsServer(("127.0.0.1", 0), handler, ctx)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"https://127.0.0.1:{self.srv.server_address[1]}"

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()
        shutil.rmtree(self.dir, ignore_errors=True)
