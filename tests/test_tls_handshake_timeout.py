"""Тесты устойчивого TLS-сервера (защита от зависших подключений)."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class TestTLSServerSource(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = (ROOT / "app_flask.py").read_text(encoding="utf-8")

    def test_handshake_timeout_defined(self):
        self.assertIn("TLS_HANDSHAKE_TIMEOUT", self.source)
        self.assertIn("settimeout(TLS_HANDSHAKE_TIMEOUT)", self.source)

    def test_handshake_runs_in_connection_thread(self):
        self.assertIn("class _TLSServer(ThreadedWSGIServer)", self.source)
        self.assertIn("def process_request_thread", self.source)
        self.assertIn(
            "wrap_socket(request, server_side=True)", self.source
        )

    def test_accept_does_not_wrap_in_main_thread(self):
        self.assertIn("def get_request", self.source)
        self.assertIn("return self.socket.accept()", self.source)

    def test_started_without_socketio_run(self):
        self.assertNotIn("socketio.run(", self.source)
        self.assertIn("_make_server().serve_forever()", self.source)


if __name__ == "__main__":
    unittest.main()
