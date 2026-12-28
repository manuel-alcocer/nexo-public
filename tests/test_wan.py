import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from apps.network import wan


class WanTests(unittest.TestCase):
    """The client against a fake gateway."""

    def setUp(self):
        test = self
        self.answer, self.calls = (200, {}), []

        class Gateway(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                test.calls.append((self.path, self.headers["Authorization"], body))
                data = json.dumps(test.answer[1]).encode()
                self.send_response(test.answer[0])
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), Gateway)
        worker = threading.Thread(target=httpd.serve_forever)
        worker.start()
        folder = TemporaryDirectory()
        token = Path(folder.name) / "token"
        token.write_text("example\n")
        for patcher in (patch("apps.network.wan.TOKEN", token),
                        patch("apps.network.wan.GATEWAY", f"http://127.0.0.1:{httpd.server_port}")):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(folder.cleanup)
        self.addCleanup(httpd.server_close)
        self.addCleanup(worker.join)
        self.addCleanup(httpd.shutdown)

    def test_status_and_change(self):
        state = {"active": "zte", "preferred": "zte", "available": ["mikrotik", "zte"]}
        self.answer = 200, state
        self.assertEqual(wan.request(), (200, state))
        self.assertEqual(wan.request("zte", "ana"), (200, state))
        self.assertEqual(self.calls, [
            ("/v1/actions/wan.status", "Bearer example", {}),
            ("/v1/actions/wan.select", "Bearer example", {"target": "zte", "user": "ana"})])

    def test_speed_does_not_switch(self):
        self.answer = 200, {"target": "zte", "down_mbps": 93.4, "latency_ms": 32}
        self.assertEqual(wan.request("zte", "ana", speed=True), self.answer)
        self.assertEqual(self.calls, [
            ("/v1/actions/wan.speed", "Bearer example", {"target": "zte", "user": "ana"})])
        self.answer = 409, {"error": "another action is running"}
        self.assertEqual(wan.request("zte", speed=True)[0], 409)

    def test_errors(self):
        self.answer = 409, {"active": "mikrotik", "error": "x"}
        status, state = wan.request("zte")
        self.assertEqual((status, state["active"]), (409, "mikrotik"))
        self.answer = 409, {"error": "another action is running"}
        self.assertEqual(wan.request("zte")[0], 409)
        for code in (401, 403, 502, 503):
            self.answer = code, {"error": "x"}
            self.assertEqual(wan.request(), (503, {"error": wan.UNREACHABLE}))
        with patch("apps.network.wan.GATEWAY", "http://127.0.0.1:1"):
            self.assertEqual(wan.request("zte")[0], 503)
