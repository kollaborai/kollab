"""PhoneLink's HTTP bridge for the Code terminal (#1896)."""

import asyncio
import json
from types import SimpleNamespace

import kollabor_engine.auth as engine_auth  # type: ignore[import-not-found]
import pytest
from fastapi import FastAPI  # type: ignore[import-not-found]
from fastapi.testclient import TestClient  # type: ignore[import-not-found]
from kollabor_engine.routes import code  # type: ignore[import-not-found]

SID = "agent@device"
TOKEN = "good-token"


class Daemon:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.answers: list[dict] = []
        self.events: asyncio.Queue = asyncio.Queue()
        self.fail: Exception | None = None

    async def code_call(self, op: str, params: dict) -> dict:
        self.calls.append((op, params))
        if self.fail and op != "terminal.detach":
            raise self.fail
        if op == "terminal.message":
            message = json.loads(params["raw"])
            result = [{"type": "ready", "sessionId": "shell-1"}] if message["type"] == "open" else []
            return {"status": 200, "body": {"success": True, "data": {"messages": result}}}
        if op == "terminal.poll":
            messages, self.answers = self.answers, []
            return {"status": 200, "body": {"success": True, "data": {"messages": messages, "ack": 7}}}
        return {"status": 200, "body": {"success": True, "data": {}}}


@pytest.fixture
def daemon(monkeypatch):
    daemon = Daemon()
    session = SimpleNamespace(session_id=SID, alive=True, state=daemon)
    registry = {SID: session}
    monkeypatch.setattr(code, "get_session_registry", lambda: registry)
    daemon.session = session
    session.subscribe_terminal = lambda _link, after_seq=None: daemon.events
    session.unsubscribe_terminal = lambda _link, _queue: None
    session.discard_terminal_history = lambda _link: None
    daemon.registry = registry
    return daemon


@pytest.fixture
def client(monkeypatch, tmp_path, daemon):
    monkeypatch.delenv("KOLLAB_ENGINE_BYPASS_AUTH", raising=False)
    monkeypatch.setattr(engine_auth, "_current_token", TOKEN)
    monkeypatch.setattr(engine_auth, "_token_file", lambda: tmp_path / "engine.token")
    app = FastAPI()
    app.include_router(code.router)
    with TestClient(app) as test_client:
        test_client.headers["Authorization"] = f"Bearer {TOKEN}"
        yield test_client


def url(path: str, session: str = SID) -> str:
    return f"/sessions/{session}/code/terminal/links{path}"


def open_link(client) -> str:
    response = client.post(url(""))
    assert response.status_code == 200
    return response.json()["data"]["link"]


def test_open_forwards_open_and_returns_a_link(client, daemon):
    link = open_link(client)
    assert link
    response = client.post(url(f"/{link}/messages"), json={"messages": ['{"type":"open","cols":80,"rows":24}']})
    assert response.json()["messages"] == [{"type": "ready", "sessionId": "shell-1"}]
    assert daemon.calls[-1] == ("terminal.message", {"link": link, "raw": '{"type":"open","cols":80,"rows":24}'})


def test_messages_preserve_order_and_coalesce_adjacent_input(client, daemon):
    link = open_link(client)
    raws = [
        '{"type":"input","data":"a"}',
        '{"type":"input","data":"b"}',
        '{"type":"resize","cols":90,"rows":30}',
        '{"type":"close"}',
    ]
    response = client.post(url(f"/{link}/messages"), json={"messages": raws})
    forwarded = [params["raw"] for op, params in daemon.calls if op == "terminal.message"]
    assert [json.loads(raw) for raw in forwarded] == [
        {"type": "input", "data": "ab"}, {"type": "resize", "cols": 90, "rows": 30}, {"type": "close"}
    ]
    assert response.status_code == 200


def test_poll_returns_output_and_ack_and_uses_short_daemon_polls(client, daemon):
    link = open_link(client)
    daemon.events.put_nowait({
        "type": "terminal_output", "link": link, "ack": 7,
        "messages": [{"type": "output", "data": "hello"}],
    })
    response = client.post(url(f"/{link}/poll"), json={"ack": None})
    assert response.json() == {"ack": 7, "messages": [{"type": "output", "data": "hello"}]}
    params = [params for op, params in daemon.calls if op == "terminal.poll"]
    assert params == []


def test_unknown_link_is_a_404_error_envelope(client):
    response = client.post(url("/unknown/poll"), json={"ack": None})
    assert response.status_code == 404
    assert response.json()["success"] is False


def test_link_created_for_another_session_is_unknown(client, daemon):
    link = open_link(client)
    daemon.registry["other@device"] = SimpleNamespace(session_id="other@device", alive=True, state=daemon)
    response = client.post(url(f"/{link}/poll", "other@device"), json={"ack": None})
    assert response.status_code == 404


def test_auth_message_is_never_forwarded(client, daemon):
    link = open_link(client)
    response = client.post(url(f"/{link}/messages"), json={"messages": ['{"type":"auth","token":"secret"}']})
    assert response.status_code == 400
    assert all(op != "terminal.message" for op, _ in daemon.calls)


def test_session_not_running_uses_code_route_error(client, daemon):
    daemon.session.alive = False
    response = client.post(url(""))
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "daemon_not_running"


def test_ninth_link_for_a_session_is_refused(client):
    for _ in range(8):
        assert open_link(client)
    response = client.post(url(""))
    assert response.status_code == 409
    assert "8" in response.json()["error"]["message"]


def test_idle_reaper_detaches_after_sixty_seconds(client, daemon, monkeypatch):
    link = open_link(client)
    now = 100.0
    monkeypatch.setattr(code, "_terminal_clock", lambda: now, raising=False)
    client.app.state.terminal_link_manager.links[link] = (SID, now - 61)
    asyncio.run(code._reap_terminal_links(SimpleNamespace(app=client.app), now))
    assert link not in client.app.state.terminal_link_manager.links
    assert daemon.calls[-1] == ("terminal.detach", {"link": link})


def test_daemon_lost_becomes_error_message_with_outdated_code(client, daemon):
    link = open_link(client)
    class RpcMethodNotFound(Exception):
        pass
    daemon.fail = RpcMethodNotFound("missing")
    daemon.events.put_nowait({"type": "daemon_closed", "outdated": True})
    response = client.post(url(f"/{link}/poll"), json={"ack": None})
    assert response.status_code == 200
    assert response.json()["messages"][0]["code"] == "daemon_outdated"


def test_delete_detaches_the_link(client, daemon):
    link = open_link(client)
    response = client.delete(url(f"/{link}"))
    assert response.status_code == 200
    assert daemon.calls[-1] == ("terminal.detach", {"link": link})


def test_an_idle_poll_ends_quietly_at_its_deadline(client, daemon, monkeypatch):
    """A long poll that sees no output answers with no messages: silence is not a lost daemon."""
    now = [1000.0]
    # Each loop check advances the fake deadline without a wall-clock sleep.
    def clock():
        now[0] += 0.5
        return now[0]
    monkeypatch.setattr(code, "_terminal_clock", clock, raising=False)
    monkeypatch.setattr(code, "TERMINAL_HTTP_POLL_SECONDS", 1.0, raising=False)
    link = open_link(client)
    answer = daemon.code_call

    async def waiting_daemon(op: str, params: dict) -> dict:
        if op == "terminal.poll":
            now[0] += params["wait"]  # the daemon waits this long for output before answering
        return await answer(op, params)

    daemon.code_call = waiting_daemon
    response = client.post(url(f"/{link}/poll"), json={"ack": 7})
    polls = [params for op, params in daemon.calls if op == "terminal.poll"]
    assert response.json() == {"ack": 7, "messages": []}
    assert polls == []


def test_a_lost_daemon_marks_the_answer_closed_and_drops_the_link(client, daemon):
    link = open_link(client)
    daemon.events.put_nowait({"type": "daemon_closed"})
    polled = client.post(url(f"/{link}/poll"), json={"ack": None}).json()
    assert polled["closed"] is True and polled["messages"][0]["type"] == "error"
    assert link not in client.app.state.terminal_link_manager.links

    link = open_link(client)
    daemon.fail = RuntimeError("gone")
    sent = client.post(url(f"/{link}/messages"), json={"messages": ['{"type":"input","data":"x"}']}).json()
    assert sent["closed"] is True and sent["messages"][-1]["type"] == "error"
    assert link not in client.app.state.terminal_link_manager.links


def test_link_registries_are_app_scoped_and_shutdown_cancels_expiry(client, daemon):
    link = open_link(client)
    task = client.app.state.terminal_link_manager.expiry_tasks[link]
    second_app = FastAPI()
    second_app.include_router(code.router)
    assert not hasattr(second_app.state, "terminal_link_manager")

    client.portal.call(code.shutdown_terminal_links, client.app)

    assert task.cancelled() or task.done()
    assert client.app.state.terminal_link_manager.links == {}


def test_a_healthy_answer_is_not_marked_closed(client, daemon):
    link = open_link(client)
    daemon.answers.append({"type": "output", "data": "hi"})
    assert "closed" not in client.post(url(f"/{link}/poll"), json={"ack": None}).json()
    assert "closed" not in client.post(url(f"/{link}/messages"), json={"messages": []}).json()


def test_the_bridge_registers_no_startup_hooks():
    """The engine app runs on a lifespan, which never calls router startup hooks: links are reaped on request."""
    assert code.router.on_startup == []
    assert code.router.on_shutdown == []
