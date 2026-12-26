import asyncio
import base64
import json
import socket
import sys
import urllib.error
from types import SimpleNamespace

import pytest
from kollabor_engine import voice_livekit
from kollabor_engine.voice_livekit import LiveKitRuntime


@pytest.mark.asyncio
async def test_phone_bridge_counts_as_a_user_in_the_room(monkeypatch):
    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def read(self):
            participants = [{"identity": "worker-v1"}, {"identity": "phone-v1"}]
            return json.dumps({"participants": participants}).encode()

    monkeypatch.setattr(
        voice_livekit,
        "_NO_PROXY",
        SimpleNamespace(open=lambda *_args, **_kwargs: Response()),
    )
    runtime = LiveKitRuntime(engine_url=lambda: "", engine_token=lambda: "")
    assert await runtime._user_in_room("room") is True


@pytest.mark.asyncio
async def test_server_health_uses_room_list_permission(monkeypatch):
    class Response:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def read(self):
            return b'{"rooms":[]}'

    class Twirp:
        def open(self, request, **_kwargs):
            payload = request.headers["Authorization"].split(".")[1]
            claims = json.loads(
                base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))
            )
            if not claims["video"].get("roomList"):
                raise urllib.error.HTTPError(
                    request.full_url, 403, "roomList permission required", {}, None
                )
            return Response()

    monkeypatch.setattr(voice_livekit, "_NO_PROXY", Twirp())
    runtime = LiveKitRuntime(engine_url=lambda: "", engine_token=lambda: "")
    runtime.port = 1234
    runtime._server = SimpleNamespace(returncode=None)
    assert await runtime._server_healthy() is True


@pytest.mark.asyncio
async def test_server_health_rejects_non_object_twirp_response(monkeypatch):
    class Response:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def read(self):
            return b"[]"

    monkeypatch.setattr(
        voice_livekit, "_NO_PROXY", SimpleNamespace(open=lambda *_a, **_k: Response())
    )
    runtime = LiveKitRuntime(engine_url=lambda: "", engine_token=lambda: "")
    runtime.port = 1234
    runtime._server = SimpleNamespace(returncode=None)
    assert await runtime._server_healthy() is False


@pytest.mark.asyncio
async def test_session_worker_config_is_sent_over_stdin_not_environment(monkeypatch):
    class Stdin:
        def __init__(self):
            self.data = bytearray()

        def write(self, data):
            self.data.extend(data)

        async def drain(self):
            return None

        def close(self):
            return None

        async def wait_closed(self):
            return None

    class Process:
        def __init__(self):
            self.stdin = Stdin()
            self.stdout = asyncio.StreamReader()
            self.stdout.feed_data(b"WORKER_READY -\n")
            self.stdout.feed_eof()
            self.returncode = None
            self.pid = 1

    process = Process()
    captured = {}

    async def spawn(*_cmd, **kwargs):
        captured.update(kwargs)
        return process

    runtime = LiveKitRuntime(
        engine_url=lambda: "http://engine",
        engine_token=lambda: "root-token",
        worker_argv=["worker"],
    )
    monkeypatch.setattr(runtime, "_ensure_server", lambda: asyncio.sleep(0))
    monkeypatch.setattr(runtime, "_worker_command", lambda: (["worker"], {}))
    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    handle = await runtime.start_session(SimpleNamespace(voice_session_id="v1", generation=1, computer=None))
    assert "KOLLAB_VOICE_WORKER_CONFIG" not in captured["env"]
    config = json.loads(process.stdin.data)
    assert config["engine_token"] == "root-token"
    assert handle.process is process


@pytest.mark.asyncio
async def test_server_retries_an_occupied_port_and_waits_for_twirp(tmp_path, monkeypatch):
    occupied = socket.socket()
    occupied.bind(("127.0.0.1", 0))
    occupied.listen()
    occupied_port = occupied.getsockname()[1]
    original_free_port = voice_livekit._free_port
    allocations = iter((occupied_port, original_free_port()))

    def free_port(kind=socket.SOCK_STREAM):
        return next(allocations) if kind == socket.SOCK_STREAM else original_free_port(kind)

    monkeypatch.setattr(voice_livekit, "_free_port", free_port)
    server = tmp_path / "fake-livekit"
    server.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        "from http.server import BaseHTTPRequestHandler, HTTPServer\n"
        "class H(BaseHTTPRequestHandler):\n"
        " def do_POST(self):\n"
        "  self.rfile.read(int(self.headers['Content-Length']))\n"
        "  body=json.dumps({'rooms': []}).encode()\n"
        "  self.send_response(200); self.send_header('Content-Length', str(len(body))); "
        "self.end_headers(); self.wfile.write(body)\n"
        " def log_message(self, *_): pass\n"
        "HTTPServer(('127.0.0.1', int(sys.argv[sys.argv.index('--port') + 1])), H).serve_forever()\n"
    )
    server.chmod(0o755)
    runtime = LiveKitRuntime(
        engine_url=lambda: "", engine_token=lambda: "", server_binary=str(server)
    )
    try:
        await runtime._ensure_server()
        assert runtime.port != occupied_port
        assert runtime._server is not None and runtime._server.returncode is None
    finally:
        await runtime.shutdown()
        occupied.close()
