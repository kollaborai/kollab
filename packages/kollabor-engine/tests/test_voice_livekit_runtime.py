"""Engine LiveKit voice runtime: fake livekit-server, fake worker, fake session."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import hmac
import json
import os
import signal
import subprocess
import sys
import textwrap
import time
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from kollabor_engine import voice_livekit, voice_runtime_host
from kollabor_engine.routes import voice as voice_routes
from kollabor_engine.voice_control import VoiceControl, decode_cursor
from kollabor_engine.voice_livekit import LiveKitRuntime, mint_livekit_jwt

FAKE_SERVER = """\
#!{py}
import json, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
class H(BaseHTTPRequestHandler):
 def do_POST(self):
  self.rfile.read(int(self.headers["Content-Length"]))
  body=json.dumps({{"rooms": []}}).encode()
  self.send_response(200)
  self.send_header("Content-Length", str(len(body)))
  self.end_headers()
  self.wfile.write(body)
 def log_message(self, *_): pass
HTTPServer(("127.0.0.1", int(sys.argv[sys.argv.index("--port") + 1])), H).serve_forever()
"""

# Enforce the local-media boundary while binding real API and UDP sockets.
TWO_PORT_SERVER = """\
#!{py}
import json, socket, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
rtc = json.loads(sys.argv[sys.argv.index("--config-body") + 1])["rtc"]
assert rtc["tcp_port"] == 0 and rtc["allow_tcp_fallback"] is False
assert rtc["enable_loopback_candidate"] is True
assert rtc["ips"]["includes"] == ["127.0.0.1/32"]
assert rtc["use_external_ip"] is False and rtc["node_ip"] == "127.0.0.1"
assert sys.argv[sys.argv.index("--bind") + 1] == "127.0.0.1"
ice = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
ice.bind(("127.0.0.1", int(rtc["udp_port"])))
class H(BaseHTTPRequestHandler):
 def do_POST(self):
  self.rfile.read(int(self.headers["Content-Length"]))
  body=json.dumps({{"rooms": []}}).encode()
  self.send_response(200)
  self.send_header("Content-Length", str(len(body)))
  self.end_headers()
  self.wfile.write(body)
 def log_message(self, *_): pass
HTTPServer(("127.0.0.1", int(sys.argv[sys.argv.index("--port") + 1])), H).serve_forever()
"""

# RoomService.ListParticipants over the rooms in $FAKE_ROOM_PEOPLE ({room: [identity]}),
# each call logged to $FAKE_ROOM_LOG with the room asked for and the token's grants.
FAKE_ROOM_SERVER = """\
#!{py}
import base64, json, os, sys
from http.server import BaseHTTPRequestHandler, HTTPServer


class Rooms(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path.endswith("/ListRooms"):
            body = json.dumps(dict(rooms=[])).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        room = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["room"]
        claims = self.headers["Authorization"].split(".")[1]
        video = json.loads(base64.urlsafe_b64decode(claims + "=" * (-len(claims) % 4)))["video"]
        with open(os.environ["FAKE_ROOM_LOG"], "a") as log:
            log.write(json.dumps([self.path, room, video]) + "\\n")
        with open(os.environ["FAKE_ROOM_PEOPLE"]) as people:
            here = json.load(people).get(room, [])
        body = json.dumps(dict(participants=[dict(identity=who) for who in here])).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


HTTPServer(("127.0.0.1", int(sys.argv[sys.argv.index("--port") + 1])), Rooms).serve_forever()
"""

FAKE_WORKER = """\
import json, os, signal, sys, time
cfg = json.loads(sys.stdin.buffer.read())
log = os.environ["FAKE_WORKER_LOG"]
with open(log + ".cfg", "w") as f: json.dump(cfg, f)
def stop(*_):
    with open(log, "a") as f: f.write("sigterm\\n")
    sys.exit(0)
signal.signal(signal.SIGTERM, stop)
print("WORKER_READY -", flush=True)
while True: time.sleep(0.1)
"""


class FakeSession:
    def __init__(self, session_id="s1"):
        self.session_id = session_id
        self.alive = True
        self.agent = "lapis"
        self.daemon = None
        self.profile = SimpleNamespace(
            name="p1", provider="openai", base_url="https://api.openai.com/v1"
        )
        self.queues = []
        self.sent = []
        self.script = []
        self.revokes = []
        self.modes = []  # (on, style) of each voice mode call
        self.running = set()

    def subscribe(self):
        q = asyncio.Queue()
        self.queues.append(q)
        return q

    def unsubscribe(self, q):
        if q in self.queues:
            self.queues.remove(q)

    async def send_message(self, message, *, request_id, thread_id, origin_context):
        self.sent.append((message, request_id, thread_id, origin_context))
        events = list(self.script)

        async def emit():
            for ev in events:
                await asyncio.sleep(0.01)
                for q in list(self.queues):
                    q.put_nowait({**ev, "request_id": request_id})

        asyncio.create_task(emit())
        return {"accepted": True, "queued": True, "request_id": request_id}

    async def cancel_owned_turn(self, request_id):
        return {"cancelled": True}

    async def voice_admission(self, action, **params):
        self.revokes.append((action, params))
        return {"revoked": True}

    async def voice_mode(self, on, style=""):
        self.modes.append((on, style))

    def running_turns(self):
        return set(self.running)


@pytest_asyncio.fixture
async def rig(tmp_path, monkeypatch):
    server = tmp_path / "livekit-server"
    server.write_text(FAKE_SERVER.format(py=sys.executable))
    server.chmod(0o755)
    worker = tmp_path / "worker.py"
    worker.write_text(FAKE_WORKER)
    log = tmp_path / "worker.log"
    session = FakeSession()
    registry = {"s1": session}
    runtime = LiveKitRuntime(
        engine_url=lambda: "http://127.0.0.1:1",
        engine_token=lambda: "tok",
        server_binary=str(server),
        worker_argv=[sys.executable, str(worker)],
        worker_env={"FAKE_WORKER_LOG": str(log)},
    )
    control = VoiceControl(
        runtime=runtime,
        registry=lambda: registry,
        platform_supported=lambda: True,
        poll_interval=0.02,
    )
    app = FastAPI()
    app.state.voice = control
    app.include_router(voice_routes.router)
    yield SimpleNamespace(
        control=control, runtime=runtime, session=session, app=app, log=log
    )
    # The fake server and workers run in their own process groups; a test that
    # fails before its own shutdown must not leave them running.
    await control.shutdown()


def client(app):
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://t"
    )


async def wait_for(predicate, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        value = predicate()
        if value:
            return value
        await asyncio.sleep(0.02)
    raise AssertionError("timed out")


async def ready_session(rig, http):
    created = await http.post("/sessions/s1/voice", json={})
    assert created.status_code == 202, created.text
    view = created.json()
    for _ in range(250):
        got = (await http.get(f"/voice/sessions/{view['voice_session_id']}")).json()
        if got["state"] == "ready":
            return got
        await asyncio.sleep(0.02)
    raise AssertionError(got)


def b64d(part):
    return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))


def transcript(view, text="hello there", turn=None):
    return {
        "transcript_id": str(uuid4()),
        "voice_session_id": view["voice_session_id"],
        "turn_id": turn or str(uuid4()),
        "generation": view["generation"],
        "speaker": "user",
        "revision": 1,
        "final": True,
        "display_text": text,
        "spoken_text": None,
        "language": "en",
        "observed_at_utc_ms": 1,
    }


def test_jwt_is_hs256_with_grants():
    token = mint_livekit_jwt(
        "k",
        "secret",
        identity="me",
        video={"room": "r", "roomJoin": True},
        expires_at_s=2000,
        now_s=1000,
    )
    head, body, sig = token.split(".")
    assert b64d(head) == {"alg": "HS256", "typ": "JWT"}
    claims = b64d(body)
    assert (claims["iss"], claims["sub"], claims["exp"], claims["video"]["room"]) == (
        "k",
        "me",
        2000,
        "r",
    )
    expected = (
        base64.urlsafe_b64encode(
            hmac.new(b"secret", f"{head}.{body}".encode(), hashlib.sha256).digest()
        )
        .rstrip(b"=")
        .decode()
    )
    assert sig == expected


async def test_full_voice_turn(rig):
    async with client(rig.app) as http:
        view = await ready_session(rig, http)
        assert (
            view["remote_llm"] is True and view["remote_llm_host"] == "api.openai.com"
        )
        assert view["agent_id"] == "lapis"

        ticket = (
            await http.post(
                f"/voice/sessions/{view['voice_session_id']}/join",
                json={"generation": 1},
            )
        ).json()
        claims = b64d(ticket["participant_token"].split(".")[1])
        assert claims["video"]["room"] == ticket["room_name"]
        assert claims["video"]["canPublishSources"] == ["microphone"]
        assert (
            ticket["livekit_url"] == rig.runtime.livekit_url
            and "127.0.0.1" in ticket["livekit_url"]
        )
        cfg = json.loads((rig.log.parent / "worker.log.cfg").read_text())
        assert cfg["livekit_url"] == ticket["livekit_url"]
        assert cfg["room"] == ticket["room_name"] and cfg["engine_token"] == "tok"

        stream = await rig.control.subscribe(view["voice_session_id"], None)
        events = []

        async def collect():
            async for e in stream:
                events.append(e)

        task = asyncio.create_task(collect())
        body = transcript(view)
        resp = await http.post(
            f"/voice/sessions/{view['voice_session_id']}/turns", json=body
        )
        assert resp.status_code == 200
        assert resp.json() == {"accepted": True, "turn_id": body["turn_id"], "duplicate": False}
        # duplicate turn = idempotent, no second send
        dup = await http.post(
            f"/voice/sessions/{view['voice_session_id']}/turns", json=body
        )
        assert dup.json()["duplicate"] is True and len(rig.session.sent) == 1
        message, request_id, _thread, ctx = rig.session.sent[0]
        assert (
            message == "hello there"
            and request_id == body["turn_id"]
            and ctx["source"] == "livekit_voice"
        )

        def heard():
            return [e["payload"] for e in events if e["event"] == "voice.transcript"]

        await wait_for(heard)
        [words] = heard()  # once, though the turn came twice
        assert (words["speaker"], words["display_text_chunk"]) == ("user", "hello there")
        # metrics and the states past admission are the worker's to report
        assert not any(e["event"] == "voice.metrics" for e in events)
        states = [e["payload"].get("state") for e in events if e["event"] == "voice.state"]
        assert "thinking" not in states and "speaking" not in states

        stopped = await http.request(
            "DELETE",
            f"/voice/sessions/{view['voice_session_id']}",
            json={"generation": 1, "reason": "user"},
        )
        assert stopped.status_code == 200 and stopped.json()["generation"] == 2
        stale = await http.post(
            f"/voice/sessions/{view['voice_session_id']}/join", json={"generation": 1}
        )
        assert stale.status_code == 409 and stale.json()["code"] == "stale_generation"
        await wait_for(lambda: not rig.control.runtime._workers)
        await asyncio.wait_for(task, 3)
        assert events[-1]["payload"].get("state") == "stopped"
        # the worker stops on SIGTERM, nothing is posted to it
        await wait_for(lambda: rig.log.exists() and "sigterm" in rig.log.read_text())
        assert rig.log.read_text().count("sigterm") == 1
        # a stop revokes the generation's capabilities in the daemon too
        await wait_for(
            lambda: any(a == "revoke_generation" for a, _ in rig.session.revokes)
        )

    server_pid = rig.runtime._server.pid
    await rig.control.shutdown()
    await wait_for(lambda: _gone(server_pid))


def _gone(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


async def test_late_events_after_stop_never_publish(rig):
    async with client(rig.app) as http:
        view = await ready_session(rig, http)
        sid = view["voice_session_id"]
        await http.request(
            "DELETE", f"/voice/sessions/{sid}", json={"generation": 1, "reason": "user"}
        )
        published = []
        orig = rig.control.hub.publish
        rig.control.hub.publish = lambda v, e, p, **k: published.append(
            (v.generation, e)
        ) or orig(v, e, p, **k)
        ok = await rig.control._emit(sid, 1, "voice.transcript", {"x": 1})
        assert ok is False and published == []
    await rig.control.shutdown()


async def test_a_worker_that_exits_by_itself_ends_its_session(rig):
    async with client(rig.app) as http:
        view = await ready_session(rig, http)
        sid = view["voice_session_id"]
        published = []
        orig = rig.control.hub.publish
        rig.control.hub.publish = lambda v, e, p, **k: published.append(
            (e, p)
        ) or orig(v, e, p, **k)
        (worker,) = rig.runtime._workers.values()
        os.kill(worker.process.pid, signal.SIGKILL)  # a crash: the engine never stopped it
        for _ in range(250):
            got = (await http.get(f"/voice/sessions/{sid}")).json()
            if got["state"] != "ready":
                break
            await asyncio.sleep(0.02)
        gone = {"state": "error", "detail": "The voice worker stopped.", "retryable": True}
        assert {k: got[k] for k in gone} == gone
        await wait_for(lambda: ("voice.state", gone) in published)
        assert not rig.runtime._workers
        # the next create starts a new session, and a stop of ours is not a crash
        fresh = await ready_session(rig, http)
        nid = fresh["voice_session_id"]
        assert nid != sid
        await http.request(
            "DELETE", f"/voice/sessions/{nid}", json={"generation": 1, "reason": "user"}
        )
        await wait_for(lambda: rig.control.host._sessions[nid].state == "stopped")
        await asyncio.sleep(0.1)
        assert rig.control.host._sessions[nid].state == "stopped"
    await rig.control.shutdown()


@pytest.fixture
def rooms(rig, tmp_path, monkeypatch):
    """The rig on a server that says who is in each room; here(room, *identities) sets it."""
    (tmp_path / "livekit-server").write_text(FAKE_ROOM_SERVER.format(py=sys.executable))
    people, calls = tmp_path / "people.json", tmp_path / "rooms.log"
    monkeypatch.setenv("FAKE_ROOM_PEOPLE", str(people))
    monkeypatch.setenv("FAKE_ROOM_LOG", str(calls))
    monkeypatch.setattr(voice_livekit, "PRESENCE_POLL_S", 0.05)
    monkeypatch.setattr(voice_livekit, "USER_GONE_GRACE_S", 0.4)
    monkeypatch.setattr(voice_runtime_host, "HANDOUT_GRACE_S", 0.3)

    def here(room, *identities):
        staged = tmp_path / "people.next"
        staged.write_text(json.dumps({room: list(identities)}))
        staged.replace(people)

    def asked():
        return [json.loads(line) for line in calls.read_text().splitlines()]

    here("none")
    return SimpleNamespace(here=here, asked=asked)


async def _state(http, sid):
    return (await http.get(f"/voice/sessions/{sid}")).json()


async def test_a_room_its_user_left_ends_once_they_stay_gone(rig, rooms, monkeypatch):
    """A closed or reloaded page sends no stop: the Engine ends the room after the grace."""
    for name in ("http_proxy", "HTTP_PROXY"):  # the server is asked directly, never through a proxy
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    for name in ("no_proxy", "NO_PROXY"):
        monkeypatch.delenv(name, raising=False)
    async with client(rig.app) as http:
        view = await ready_session(rig, http)
        sid = view["voice_session_id"]
        room, user = f"kollab-{sid}-g1", f"user-engine-{sid[:8]}"
        rooms.here(room, f"worker-{sid}", user)
        await asyncio.sleep(0.8)  # twice the grace, with the user in the room
        assert (await _state(http, sid))["state"] == "ready"

        rooms.here(room, f"worker-{sid}")  # the page reloads
        await asyncio.sleep(0.2)
        again = (await http.post("/sessions/s1/voice", json={})).json()
        assert again["voice_session_id"] == sid  # its next start rejoins this room
        rooms.here(room, f"worker-{sid}", user)
        await asyncio.sleep(0.8)
        assert (await _state(http, sid))["state"] == "ready"

        rooms.here(room, f"worker-{sid}")  # the page closes
        await wait_for(lambda: rig.control.host._sessions[sid].state == "stopped")
        got = await _state(http, sid)
        assert (got["state"], got["generation"]) == ("stopped", 2)
        assert "sigterm" in rig.log.read_text() and not rig.runtime._workers
        asked = rooms.asked()
        assert {(path, name) for path, name, _ in asked} == {
            ("/twirp/livekit.RoomService/ListParticipants", room)
        }
        assert all(video == {"room": room, "roomAdmin": True} for *_, video in asked)
        fresh = (await http.post("/sessions/s1/voice", json={})).json()
        assert fresh["voice_session_id"] != sid
    await rig.control.shutdown()


async def test_a_room_nobody_joins_ends_and_one_the_server_cannot_list_stays(rig, rooms, tmp_path):
    async with client(rig.app) as http:
        view = await ready_session(rig, http)
        sid = view["voice_session_id"]
        await wait_for(lambda: rig.control.host._sessions[sid].state == "stopped")

        (tmp_path / "people.json").write_text("not json")  # every answer is an error
        view = await ready_session(rig, http)
        await asyncio.sleep(1.0)
        assert (await _state(http, view["voice_session_id"]))["state"] == "ready"
    await rig.control.shutdown()


async def test_an_open_events_stream_keeps_the_session_alive_and_closes_its_listener(
    rig, rooms
):
    """A phone that only listens to events is a user: alive while open, grace once closed."""
    closed = []
    real_closed = rig.control.host.listener_closed

    async def spied_closed(voice_session_id):
        closed.append(voice_session_id)
        await real_closed(voice_session_id)

    rig.control.host.listener_closed = spied_closed
    async with client(rig.app) as http:
        view = await ready_session(rig, http)
        sid = view["voice_session_id"]
        record = rig.control.host._sessions[sid]

        async def listen():
            # ASGI runs the whole response here, so the stream must run as a task
            async with http.stream("GET", f"/voice/sessions/{sid}/events") as events:
                assert events.status_code == 200
                async for _ in events.aiter_lines():
                    pass

        listening = asyncio.create_task(listen())
        await asyncio.sleep(1.0)  # past both graces: abandonment alone would have ended it
        assert (await _state(http, sid))["state"] == "ready"  # the listener keeps it in use
        assert record.listeners == 1

        stopped = await http.request(
            "DELETE", f"/voice/sessions/{sid}", json={"generation": 1, "reason": "user"}
        )
        assert stopped.status_code == 200
        await asyncio.wait_for(listening, timeout=5)  # the stop ends the stream

        assert closed == [sid]  # the generator's finally closed the listener
        assert record.listeners == 0
    await rig.control.shutdown()


async def test_cursor_replay_and_generation_reset(rig):
    async with client(rig.app) as http:
        view = await ready_session(rig, http)
        sid = view["voice_session_id"]
        await asyncio.sleep(0.1)
        ring = list(rig.control.hub._streams[sid].ring)
        assert ring
        stream = await rig.control.subscribe(sid, voice_routes.encode_cursor(sid, 1, 0))
        first = await anext(stream)
        assert first["sequence"] == ring[0]["sequence"]
        await stream.aclose()
        other = await rig.control.subscribe(sid, voice_routes.encode_cursor(sid, 7, 3))
        reset = await anext(other)
        assert (
            reset["event"] == "voice.cursor_reset"
            and reset["payload"]["reason"] == "generation_changed"
        )
        await other.aclose()
        bad = await http.get(
            f"/voice/sessions/{sid}/events",
            params={"cursor": voice_routes.encode_cursor(str(uuid4()), 1, 1)},
        )
        assert bad.status_code == 409 and bad.json()["code"] == "cursor_mismatch"
        assert decode_cursor(voice_routes.encode_cursor(sid, 1, 2)) == (sid, 1, 2)
    await rig.control.shutdown()


async def test_missing_server_binary_is_runtime_unavailable(rig):
    rig.runtime._server_binary = "/nonexistent/livekit-server"
    async with client(rig.app) as http:
        created = (await http.post("/sessions/s1/voice", json={})).json()
        for _ in range(100):
            got = (
                await http.get(f"/voice/sessions/{created['voice_session_id']}")
            ).json()
            if got["state"] == "error":
                break
            await asyncio.sleep(0.02)
        assert got["state"] == "error" and got["retryable"] is True
    await rig.control.shutdown()


async def test_two_servers_on_one_machine_each_get_their_own_ice_port(tmp_path):
    # TCP mux ignores LiveKit's bind address. Keep local media on filtered UDP,
    # with separate ports so two engines can run without sharing a media socket.
    server = tmp_path / "livekit-server"
    server.write_text(TWO_PORT_SERVER.format(py=sys.executable))
    server.chmod(0o755)
    runtimes = [
        LiveKitRuntime(
            engine_url=lambda: "http://127.0.0.1:1",
            engine_token=lambda: "tok",
            server_binary=str(server),
        )
        for _ in range(2)
    ]
    try:
        for runtime in runtimes:
            await runtime._ensure_server()
        assert len({runtimes[0].rtc_udp_port, runtimes[1].rtc_udp_port, 0}) == 3
    finally:
        for runtime in runtimes:
            await runtime.shutdown()


async def test_unknown_session_and_other_session_are_404(rig):
    async with client(rig.app) as http:
        assert (await http.post("/sessions/nope/voice", json={})).status_code == 404
        assert (await http.get(f"/voice/sessions/{uuid4()}")).status_code == 404
    await rig.control.shutdown()


async def test_worker_events_and_control_auth(rig):
    async with client(rig.app) as http:
        view = await ready_session(rig, http)
        sid = view["voice_session_id"]
        await http.post(
            f"/voice/sessions/{sid}/events",
            json={
                "event": "voice.state",
                "generation": 1,
                "turn_id": None,
                "payload": {
                    "state": "downloading",
                    "model": "parakeet",
                    "bytes_done": 5,
                    "bytes_total": 10,
                },
            },
        )
        stale = await http.post(
            f"/voice/sessions/{sid}/events",
            json={
                "event": "voice.state",
                "generation": 9,
                "payload": {"state": "listening"},
            },
        )
        assert stale.status_code == 409
        got = [
            e
            for e in rig.control.hub._streams[sid].ring
            if e["payload"].get("state") == "downloading_models"
        ]
        assert got[0]["payload"]["download"] == {
            "model": "parakeet",
            "bytes_done": 5,
            "bytes_total": 10,
        }
    await rig.control.shutdown()


def test_server_dies_with_engine_even_when_engine_is_killed(tmp_path):
    """The supervisor watchdog kills livekit-server when its parent pid vanishes."""
    parent = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    pidfile = tmp_path / "pid"
    # Like livekit-server, it outlives a SIGTERM: it drains rooms that only the
    # dead engine could end.
    child = textwrap.dedent(f"""\
        import os, signal
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        open({str(pidfile)!r}, "w").write(str(os.getpid()))
        import time; time.sleep(60)""")
    script = tmp_path / "srv.py"
    script.write_text(child)
    sup = subprocess.Popen(
        [
            "/bin/sh",
            "-c",
            voice_livekit._SUPERVISE,
            "sh",
            str(parent.pid),
            sys.executable,
            str(script),
        ],
        start_new_session=True,
    )
    try:
        end = time.monotonic() + 60
        pid = ""
        while time.monotonic() < end:
            pid = pidfile.read_text() if pidfile.exists() else ""
            if pid:
                break
            time.sleep(0.05)
        assert pid, "server PID file remained empty for 60 seconds"
        srv_pid = int(pid)
        os.kill(srv_pid, 0)
        parent.send_signal(signal.SIGKILL)
        parent.wait()
        end = time.monotonic() + 6
        while time.monotonic() < end and not _gone(srv_pid):
            time.sleep(0.1)
        assert _gone(srv_pid)
    finally:
        try:
            os.killpg(sup.pid, signal.SIGKILL)
        except ProcessLookupError, PermissionError:
            pass
        sup.wait()


# Like livekit-server, it outlives a SIGTERM: it drains its rooms first.
DRAINING_SERVER = """\
#!{py}
import os, signal, socket, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
signal.signal(signal.SIGTERM, signal.SIG_IGN)
open({pidfile!r}, "w").write(str(os.getpid()))
port = int(sys.argv[sys.argv.index("--port") + 1])
class H(BaseHTTPRequestHandler):
 def do_POST(self):
  self.rfile.read(int(self.headers["Content-Length"]))
  body=b'{{"rooms":[]}}'
  self.send_response(200)
  self.send_header("Content-Length", str(len(body)))
  self.end_headers()
  self.wfile.write(body)
 def log_message(self, *_): pass
HTTPServer(("127.0.0.1", port), H).serve_forever()
"""


async def test_a_clean_shutdown_kills_the_server_without_waiting_for_a_drain(tmp_path):
    server = tmp_path / "livekit-server"
    pidfile = tmp_path / "pid"
    server.write_text(DRAINING_SERVER.format(py=sys.executable, pidfile=str(pidfile)))
    server.chmod(0o755)
    runtime = LiveKitRuntime(
        engine_url=lambda: "http://127.0.0.1:1",
        engine_token=lambda: "tok",
        server_binary=str(server),
    )
    await runtime._ensure_server()
    srv_pid = int(pidfile.read_text())
    try:
        await runtime.shutdown()
        await wait_for(lambda: _gone(srv_pid), timeout=2.0)
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.kill(srv_pid, signal.SIGKILL)


def test_the_engine_waits_for_a_worker_longer_than_it_waits_for_its_models():
    import ast

    import kollabor_voice

    source = (Path(kollabor_voice.__file__).parent / "livekit_worker.py").read_text()
    (models_wait,) = [
        node.value.value
        for node in ast.parse(source).body
        if isinstance(node, ast.Assign)
        and getattr(node.targets[0], "id", None) == "READY_TIMEOUT_S"
    ]
    # a first-run download the worker still waits for must not be killed here
    assert voice_livekit.WORKER_READY_TIMEOUT_S > models_wait


# --- /turns ----------------------------------------------------------------------


async def test_latency_stage_names_map(rig):
    for stage in ("stt", "llm_first_token", "first_audio", "total_turn"):
        merged = rig.control._merge_latency("t1", {"stage": stage, "ms": 5})
    assert merged == {
        "stt_ms": 5,
        "llm_first_token_ms": 5,
        "first_audio_ms": 5,
        "total_turn_ms": 5,
    }
    await rig.control.shutdown()


async def test_a_refused_turn_is_an_http_error(rig):
    async with client(rig.app) as http:
        view = await ready_session(rig, http)
        body = transcript(view)
        body["generation"] = 9
        resp = await http.post(
            f"/voice/sessions/{view['voice_session_id']}/turns", json=body
        )
        assert resp.status_code == 409 and resp.json()["code"] == "stale_generation"
        assert rig.session.sent == []
    await rig.control.shutdown()


def test_child_output_goes_to_the_log_dir_and_starts_over_when_big(tmp_path):
    runtime = LiveKitRuntime(engine_url=lambda: "", engine_token=lambda: "", log_dir=tmp_path / "logs")
    with runtime._log("livekit-worker.log") as log:
        log.write(b"worker died: boom\n")
    path = tmp_path / "logs" / "livekit-worker.log"
    assert path.read_bytes() == b"worker died: boom\n"
    path.write_bytes(b"x" * 5_000_001)
    with runtime._log("livekit-worker.log") as log:
        log.write(b"fresh\n")
    assert path.read_bytes() == b"fresh\n"
    # no log dir (tests, embedders): output goes nowhere, as before
    with LiveKitRuntime(engine_url=lambda: "", engine_token=lambda: "")._log("x") as log:
        assert log == asyncio.subprocess.DEVNULL
