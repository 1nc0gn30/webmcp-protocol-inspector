"""Loopback + traversal + input guards for the WebMCP Protocol Suite server.

Live-server tests run on ephemeral ports (never :8142): Host allowlisting,
trusted-origin CORS echo, 1 MiB body caps, malformed-input 400s, static
traversal rejection, and neutral security banners.
"""
import http.client
import json
import sys
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server import (
    SAMPLE_PRESETS,
    WebMcpHandler,
    _is_trusted_host,
    _safe_rel,
    audit_schema,
)

GUARD_PORT = 18239


def _raw(method, target, host="127.0.0.1", origin=None, body=None):
    conn = http.client.HTTPConnection("127.0.0.1", GUARD_PORT, timeout=10.0)
    hdrs = {"Host": host}
    if origin is not None:
        hdrs["Origin"] = origin
    data = None
    if body is not None:
        data = body if isinstance(body, bytes) else body.encode("utf-8")
        hdrs["Content-Type"] = "application/json"
        hdrs["Content-Length"] = str(len(data))
    try:
        conn.request(method, target, body=data, headers=hdrs)
        resp = conn.getresponse()
        payload = resp.read()
        headers = dict(resp.getheaders())
        status = resp.status
    except (BrokenPipeError, ConnectionResetError, http.client.HTTPException, OSError):
        status, payload, headers = "TRANSPORT-REFUSED", b"", {}
    conn.close()
    return status, headers, payload


class TestWebmcpHelpers(unittest.TestCase):
    def test_trusted_hosts(self):
        self.assertTrue(_is_trusted_host("127.0.0.1:18239"))
        self.assertTrue(_is_trusted_host("localhost"))
        self.assertTrue(_is_trusted_host("[::1]:18239"))
        self.assertFalse(_is_trusted_host("evil.example"))
        self.assertFalse(_is_trusted_host("8.8.8.8"))
        self.assertFalse(_is_trusted_host(""))
        self.assertFalse(_is_trusted_host(None))

    def test_safe_rel(self):
        self.assertEqual(_safe_rel("/index.html"), "index.html")
        self.assertEqual(_safe_rel("/"), "")
        self.assertEqual(_safe_rel("/../../etc/passwd"), "")
        self.assertEqual(_safe_rel("/%2e%2e/%2e%2e/etc/passwd"), "")
        self.assertEqual(_safe_rel("/C:/Windows/win.ini"), "")

    def test_audit_schema_rejects_nondict(self):
        res = audit_schema(["not", "a", "dict"])
        self.assertLess(res["score"], 50)


class TestWebmcpLiveGuards(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", GUARD_PORT), WebMcpHandler)
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()

    def test_evil_host_403(self):
        status, _, _ = _raw("GET", "/health", host="evil.example")
        self.assertEqual(status, 403)
        status, _, _ = _raw("POST", "/api/inspect", host="8.8.8.8", body="{}")
        self.assertEqual(status, 403)

    def test_evil_origin_post_403(self):
        status, _, payload = _raw("POST", "/api/inspect", origin="https://evil.example",
                                  body=json.dumps({"schema": SAMPLE_PRESETS[0]}))
        self.assertEqual(status, 403)
        self.assertIn(b"cross-origin", payload)

    def test_local_origin_post_ok(self):
        status, _, payload = _raw("POST", "/api/inspect", origin="http://127.0.0.1:3000",
                                  body=json.dumps({"schema": SAMPLE_PRESETS[0]}))
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(payload.decode())["audit"]["grade"], "A+")

    def test_oversized_body_413(self):
        status, _, _ = _raw("POST", "/api/inspect", body='{"schema": {"x": "' + "y" * 1_100_000 + '"}}')
        self.assertIn(status, (413, "TRANSPORT-REFUSED"))

    def test_malformed_and_nondict_400(self):
        status, _, _ = _raw("POST", "/api/inspect", body="{nope")
        self.assertEqual(status, 400)
        status, _, _ = _raw("POST", "/api/inspect", body="[1,2]")
        self.assertEqual(status, 400)

    def test_static_traversal_safe(self):
        status, _, payload = _raw("GET", "/../../etc/passwd")
        self.assertEqual(status, 200)  # SPA fallback to index.html
        self.assertNotIn(b"root:x:", payload)
        self.assertIn(b"WebMCP", payload)
        status, _, payload = _raw("GET", "/%2e%2e/%2e%2e/etc/passwd")
        self.assertNotIn(b"root:x:", payload)

    def test_banner_and_security_headers(self):
        status, headers, _ = _raw("GET", "/api/presets")
        self.assertEqual(status, 200)
        self.assertTrue(headers.get("Server", "").startswith("WebMcp"))
        self.assertEqual(headers.get("Access-Control-Allow-Origin"), "http://127.0.0.1")
        self.assertEqual(headers.get("Vary"), "Origin")
        self.assertIn("nosniff", headers.get("X-Content-Type-Options", ""))
        self.assertIn("frame-ancestors", headers.get("Content-Security-Policy", ""))

    def test_trusted_origin_echoed(self):
        _, headers, _ = _raw("GET", "/health", origin="http://localhost:3000")
        self.assertEqual(headers.get("Access-Control-Allow-Origin"), "http://localhost:3000")


if __name__ == "__main__":
    unittest.main()
