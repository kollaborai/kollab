"""The voice worker reaches the Engine on this computer, also when a proxy is set here (#3575)."""

import asyncio
import http.server
import socket
import threading

import pytest

pytest.importorskip("numpy")
pytest.importorskip("livekit.agents")

from kollabor_voice.livekit_worker import EnginePoster, WorkerConfig  # noqa: E402


def test_the_voice_worker_reaches_the_engine(monkeypatch):
    calls = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            calls.append(self.path)
            self.send_response(204)
            self.end_headers()

        def log_message(self, *args):
            pass

    with socket.socket() as probe:  # a proxy that refuses every connection: nothing listens at its port
        probe.bind(("127.0.0.1", 0))
        closed = probe.getsockname()[1]
    with http.server.HTTPServer(("127.0.0.1", 0), Handler) as engine:
        threading.Thread(target=engine.serve_forever, daemon=True).start()
        for name in ("HTTP_PROXY", "http_proxy"):
            monkeypatch.setenv(name, f"http://127.0.0.1:{closed}")
        for name in ("NO_PROXY", "no_proxy"):
            monkeypatch.delenv(name, raising=False)
        config = WorkerConfig("", "", "room", "voice-1", 1, f"http://127.0.0.1:{engine.server_address[1]}", "token")
        assert asyncio.run(EnginePoster(config).post("events", {})) is True
        engine.shutdown()
    assert calls == ["/voice/sessions/voice-1/events"]
