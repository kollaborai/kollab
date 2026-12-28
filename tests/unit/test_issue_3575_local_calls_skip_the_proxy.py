"""Kollab's calls to its own servers on this computer do not go to a proxy that is set here (#3575)."""

import asyncio
import http.server
import json
import shutil
import socket
import ssl
import subprocess
import threading

import httpx
import kollabor_webui
import kollabor_webui.server as webui
import pytest
from kollabor_engine import auth
from kollabor_engine.routes import phonelink
from starlette.requests import Request

import kollabor.cli as cli

ANSWER = {"version": "1.2.3", "info": {"title": "Kollab WebUI", "x-kollab-channel": "stable"}}


def closed_port() -> int:
    """A port of this computer where nothing listens."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.fixture(autouse=True, params=["http", "socks5"])
def proxy(request, monkeypatch):
    """A proxy of each kind that no call gets through: its address refuses every connection."""
    monkeypatch.setattr(auth, "read_token_from_disk", lambda: "token")
    monkeypatch.setattr(phonelink, "read_token_from_disk", lambda: "token")
    address = f"{request.param}://127.0.0.1:{closed_port()}"
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        for spelled in (name, name.lower()):
            monkeypatch.setenv(spelled, address)
    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def local(request, tmp_path, monkeypatch):
    """One of Kollab's own servers: (port, the calls that reached it). With the parameter "https" it has a certificate
    that only SSL_CERT_FILE makes trusted."""
    calls = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def answer(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            calls.append(f"{self.command} {self.path}")
            body = json.dumps(ANSWER).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_GET = do_POST = answer

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    if getattr(request, "param", "") == "https":
        subprocess.run(
            ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj", "/CN=127.0.0.1",
             "-addext", "subjectAltName=IP:127.0.0.1", "-keyout", "key.pem", "-out", "cert.pem"],
            cwd=tmp_path, check=True, capture_output=True,
        )
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(tmp_path / "cert.pem", tmp_path / "key.pem")
        server.socket = context.wrap_socket(server.socket, server_side=True)
        monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "cert.pem"))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_address[1], calls
    server.shutdown()
    server.server_close()


def test_the_launcher_finds_the_web_ui_that_is_running(monkeypatch, capsys, local):
    monkeypatch.setenv("KOLLAB_WEBUI_PORT", str(local[0]))
    monkeypatch.setattr(kollabor_webui, "rebuild_stale_bundle", lambda: None)
    asyncio.run(cli._handle_cli_web_ui())
    assert "already running" in capsys.readouterr().out


def test_the_launcher_sees_its_engine(monkeypatch, local):
    found = []

    def pick(_version, engine_version, *_args, **_kwargs):
        found.append(engine_version(local[0]))
        raise RuntimeError("far enough")

    monkeypatch.setenv("KOLLAB_WEBUI_PORT", str(closed_port()))
    monkeypatch.setattr(cli, "_pick_engine_port", pick)
    with pytest.raises(SystemExit):
        asyncio.run(cli._handle_cli_web_ui())
    assert found == ["1.2.3"]


def test_a_restart_reaches_the_engine(monkeypatch, local):
    monkeypatch.setattr(cli, "_webui_engine_port", lambda _port: local[0])
    assert cli._request_webui_handover(8080) is True
    assert local[1] == ["POST /handover"]


@pytest.mark.parametrize(
    ("local", "scheme"),
    [
        ("http", "http"),
        pytest.param("https", "https", marks=pytest.mark.skipif(not shutil.which("openssl"), reason="needs openssl")),
    ],
    indirect=["local"],
)
def test_the_web_ui_reaches_the_engine(local, scheme):
    app = webui.create_app(f"{scheme}://127.0.0.1:{local[0]}", bind_hosts=["127.0.0.1"])

    async def ask():
        page = httpx.ASGITransport(app=app, client=("127.0.0.1", 50000))
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=page, base_url="http://localhost:8080", trust_env=False) as client:
                return await client.get("/api/config", headers={"Origin": "http://localhost:8080"})

    assert asyncio.run(ask()).json()["engine_version"] == "1.2.3"


def test_a_phonelink_call_reaches_the_engine_that_owns_the_phones(local):
    async def body():
        return {"type": "http.request", "body": b"", "more_body": False}

    scope = {"type": "http", "method": "GET", "path": "/phonelink/state", "query_string": b"", "headers": []}
    call = Request({**scope, "scheme": "http", "server": ("test", 80)}, body)
    answer = asyncio.run(phonelink._forward(call, {"port": local[0]}))
    assert answer is not None and json.loads(answer.body) == ANSWER
