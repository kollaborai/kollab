"""The phone's notification entry, its routes, and handing a note to the relay (#3534)."""

import asyncio
import base64
import json
import logging
from types import SimpleNamespace

import pytest
import pytest_asyncio
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import FastAPI
from fastapi.testclient import TestClient
from kollabor_engine import phone_link as phone_link_module
from kollabor_engine.phone_link import MAX_PHONES, PhoneLink, management_route_allowed
from kollabor_engine.phone_notify import PhoneNotifier
from kollabor_engine.routes import stream
from kollabor_engine.routes.phonelink import router
from kollabor_engine.session import EngineSession
from kollabor_engine.session_context import SESSION_READ_CONTEXT_SCOPE_KEY, SessionReadContext

ONE, TWO = "1" * 32, "2" * 32
RELAY = "https://relay.example"
KEYS = {ONE: bytes(range(32)), TWO: bytes(range(1, 33))}


def entry(of=ONE, **changes):
    return {
        "platform": "ios", "token": of[0] * 64, "key": base64.b64encode(KEYS[of]).decode(),
        "finished": True, "approval": True, "show_text": True, **changes,
    }


def record(**more):
    return {
        "name": "My iPhone", "origin": RELAY, "network": "mine", "key": "a" * 64, "host": "b" * 64,
        "created": 1, "expires": 2, "seen": 3, **more,
    }


class Relay:
    """One phone's relay connection."""

    def __init__(self, *answers, state="online"):
        self.answers, self.state, self.sent = list(answers), state, []

    def status(self):
        return {"state": self.state}

    async def push(self, **frame):
        self.sent.append(frame)
        return self.answers.pop(0) if self.answers else "sent"

    def notes(self, phone):
        opened = []
        for frame in self.sent:
            raw = base64.b64decode(frame["sealed"])
            opened.append(json.loads(AESGCM(KEYS[phone]).decrypt(raw[:12], raw[12:], None)))
        return opened


@pytest.fixture
def link(tmp_path, monkeypatch):
    app = FastAPI()
    app.include_router(router)
    app.include_router(stream.router)
    link = PhoneLink(app, tmp_path / "phonelink")
    app.state.phone_link = link
    link.directory.mkdir()
    link.records = {ONE: record(), TWO: record()}
    link._push_platforms = {RELAY: ["ios", "android"]}

    async def ready(_origin):
        return True

    link.directory_ready = ready
    link.now = [1000.0]
    link._notifier = PhoneNotifier(clock=lambda: link.now[0])
    monkeypatch.setattr(phone_link_module, "chat_title", lambda session: "Lapis")
    return link


def as_phone(link, phone):
    """An HTTP client whose requests arrive the way the phone's own do; None is the computer."""

    async def app(scope, receive, send):
        context = SessionReadContext(owner_id="local", phone_id=phone)
        scope["state"] = {SESSION_READ_CONTEXT_SCOPE_KEY: context} if phone else {}
        await link.app(scope, receive, send)

    return TestClient(app, client=("127.0.0.1", 1))


def tell(link, text="Fixed the login test.", kind="finished", chat="sess_1"):
    link._notifier._wait(SimpleNamespace(session_id=chat), kind, text, 0, lambda: True)


# --- the entry and its routes --------------------------------------------------------

def test_a_phone_turns_its_notifications_on_reads_them_and_turns_them_off(link):
    phone = as_phone(link, ONE)
    off = {"platforms": ["ios", "android"], "on": False, "finished": True, "approval": True, "show_text": True}
    assert phone.get("/phonelink/notifications").json() == off
    assert phone.put("/phonelink/notifications", json=entry(finished=False)).status_code == 200
    shown = phone.get("/phonelink/notifications")
    assert shown.json() == {**off, "on": True, "finished": False}
    assert entry()["token"] not in shown.text and entry()["key"] not in shown.text
    saved = json.loads((link.directory / "phones.json").read_text())["phones"]
    assert saved[ONE]["notify"] == entry(finished=False)
    assert phone.delete("/phonelink/notifications").status_code == 200
    assert phone.get("/phonelink/notifications").json() == off
    assert entry()["token"] not in (link.directory / "phones.json").read_text()


def test_a_phone_never_sees_or_changes_another_phones_entry(link):
    link.records[ONE]["notify"] = entry(show_text=False)
    other = as_phone(link, TWO)
    assert other.get("/phonelink/notifications").json()["on"] is False
    assert other.put("/phonelink/notifications", json=entry(TWO)).status_code == 200
    assert other.delete("/phonelink/notifications").status_code == 200
    assert link.records[ONE]["notify"] == entry(show_text=False)


def test_the_computer_and_a_removed_phone_get_no_entry(link):
    link.records[ONE]["notify"] = entry()
    for nobody in (as_phone(link, None), as_phone(link, "3" * 32)):
        for answer in (
            nobody.get("/phonelink/notifications"),
            nobody.put("/phonelink/notifications", json=entry(TWO)),
            nobody.delete("/phonelink/notifications"),
        ):
            assert (answer.status_code, answer.json()) == (400, {"detail": "Open this on a paired phone."})
    assert link.records[ONE]["notify"] == entry()


@pytest.mark.parametrize(("says", "platforms"), [
    ({"push": ["ios"]}, ["ios"]),
    ({}, []),  # a relay from before #3535
    ({"push": "ios"}, []),
])
def test_the_relays_own_status_says_which_phones_it_reaches(link, monkeypatch, says, platforms):
    class Status:
        status = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            pass

        async def read(self, _limit):
            return json.dumps({"protocol": phone_link_module.PHONE_PROTOCOL, "ready": True, **says}).encode()

        content = property(lambda self: self)

    async def discover(origin):
        return SimpleNamespace(manifest={"endpoints": {"control": origin + "/relay/v1"}})

    monkeypatch.setattr(phone_link_module, "discover", discover)
    monkeypatch.setattr(phone_link_module, "DiscoveryStore", lambda _: SimpleNamespace(accept=lambda _: None))
    link._get_http_client = lambda: SimpleNamespace(get=lambda *_, **__: Status())
    del link.directory_ready
    assert as_phone(link, ONE).get("/phonelink/notifications").json()["platforms"] == platforms


@pytest.mark.parametrize("change", [
    {"platform": "windows"}, {"platform": ["ios"]}, {"token": "A" * 64}, {"token": "a" * 63}, {"token": 7},
    {"platform": "android", "token": "a" * 1025}, {"platform": "android", "token": "space in the token 123"},
    {"key": base64.b64encode(bytes(31)).decode()}, {"key": "not base64"}, {"key": None},
    {"finished": 1}, {"show_text": None}, {"phone": TWO},
])
def test_an_entry_in_any_other_form_is_refused_without_repeating_it(link, change):
    answer = as_phone(link, ONE).put("/phonelink/notifications", json=entry(**change))
    assert (answer.status_code, answer.json()) == (
        400, {"detail": "Your computer could not read these notification settings."})
    assert not link.records[ONE].get("notify")


def test_an_entry_that_cannot_be_saved_is_not_on(link, monkeypatch):
    def full(*_):
        raise OSError("disk full")

    monkeypatch.setattr(phone_link_module, "_save_raw", full)
    assert as_phone(link, ONE).put("/phonelink/notifications", json=entry()).status_code == 503
    assert not link.records[ONE].get("notify")


def test_a_phone_may_call_the_three_routes():
    for method in ("GET", "PUT", "DELETE"):
        assert management_route_allowed(method, "/phonelink/notifications")
    assert not management_route_allowed("POST", "/phonelink/notifications")


@pytest.mark.asyncio
async def test_a_damaged_entry_never_costs_the_pairing_and_eight_long_ones_fit(link, tmp_path):
    longest = entry(platform="android", token="t" * 1024)
    phones = {f"{n:032x}": record(name="🦉" * 48, network="n" * 128, notify=longest) for n in range(MAX_PHONES)}
    broken = next(iter(phones))
    phones[broken]["notify"] = {"platform": "ios", "token": 5}
    (link.directory / "phones.json").write_text(json.dumps({"version": 1, "phones": phones}))
    restored = PhoneLink(SimpleNamespace(), link.directory)
    try:
        await restored.start()
        assert set(restored.records) == set(phones)
        assert "notify" not in restored.records.pop(broken)
        assert all(row["notify"] == longest for row in restored.records.values())
    finally:
        await restored.close()


# --- to the relay -----------------------------------------------------------------------

@pytest.mark.asyncio
async def test_every_phone_that_wants_it_gets_its_own_sealed_note(link):
    link.records[ONE]["notify"], link.records[TWO]["notify"] = entry(), entry(TWO, show_text=False)
    link.clients = {ONE: Relay(), TWO: Relay()}
    tell(link)
    await link._send_notes()
    told = {"v": 1, "title": "Lapis", "session": "sess_1", "kind": "finished"}
    assert link.clients[ONE].notes(ONE) == [{**told, "body": "Finished: Fixed the login test."}]
    assert link.clients[TWO].notes(TWO) == [{**told, "body": "Finished"}]
    [frame] = link.clients[ONE].sent
    assert (frame["platform"], frame["token"]) == ("ios", "1" * 64)
    assert frame["replace"] == link.clients[TWO].sent[0]["replace"] and len(frame["replace"]) == 32
    await link._send_notes()
    assert len(link.clients[ONE].sent) == 1


@pytest.mark.asyncio
async def test_a_switched_off_kind_and_a_phone_without_an_entry_get_nothing(link):
    link.records[ONE]["notify"] = entry(finished=False)
    link.clients = {ONE: Relay(), TWO: Relay()}
    tell(link)
    tell(link, "npm install", "approval", "sess_2")
    await link._send_notes()
    assert [note["body"] for note in link.clients[ONE].notes(ONE)] == ["Needs approval: npm install"]
    assert link.clients[TWO].sent == []


@pytest.mark.asyncio
async def test_a_relay_that_cannot_reach_the_platform_is_never_asked(link):
    link.records[ONE]["notify"] = entry()
    link.clients = {ONE: Relay()}
    link._push_platforms = {RELAY: ["android"]}
    tell(link)
    await link._send_notes()
    link._push_platforms = {RELAY: ["ios"]}
    await link._send_notes()
    assert link.clients[ONE].sent == []


@pytest.mark.asyncio
@pytest.mark.parametrize("away", ["no connection", "offline", "relay check fails", "relay not ready"])
@pytest.mark.parametrize(("seconds", "bodies"), [(299, ["Finished: Second."]), (300, [])])
async def test_a_note_waits_five_minutes_for_the_relay_and_only_the_newest(link, away, seconds, bodies):
    link.records[ONE]["notify"] = entry()
    relay, ready = Relay(state="offline" if away == "offline" else "online"), link.directory_ready
    link.clients = {} if away == "no connection" else {ONE: relay}

    async def failing(_origin):
        if away == "relay check fails":
            raise OSError("no route")
        return False

    if away.startswith("relay"):
        link.directory_ready = failing
    tell(link, "First.")
    await link._send_notes()
    link.now[0] += 60
    tell(link, "Second.")
    await link._send_notes()
    assert relay.sent == []
    link.now[0] += seconds
    link.clients, relay.state, link.directory_ready = {ONE: relay}, "online", ready
    await link._send_notes()
    assert [note["body"] for note in relay.notes(ONE)] == bodies
    assert link._notes == {}


@pytest.mark.asyncio
@pytest.mark.parametrize(("answers", "pushes"), [
    (["limited", "limited", "sent"], 2), (["busy", "sent"], 2), (["unavailable"], 1), (["failed"], 1), (["what"], 1),
])
async def test_a_busy_relay_is_asked_once_more_after_thirty_seconds(link, answers, pushes):
    link.records[ONE]["notify"] = entry()
    link.clients = {ONE: Relay(*answers)}
    tell(link)
    await link._send_notes()
    link.now[0] += 29
    await link._send_notes()
    assert len(link.clients[ONE].sent) == 1
    for _ in range(3):
        link.now[0] += 30
        await link._send_notes()
    assert len(link.clients[ONE].sent) == pushes
    assert link._notes == {}


@pytest.mark.asyncio
async def test_a_dead_token_ends_the_phones_notifications_but_not_a_newer_one(link):
    link.records[ONE]["notify"] = entry()
    link.clients = {ONE: Relay("gone")}
    tell(link)
    await link._send_notes()
    assert not link.records[ONE]["notify"]
    assert "1" * 64 not in (link.directory / "phones.json").read_text()

    link.now[0] += 30
    link.records[ONE]["notify"] = entry()
    relay = link.clients[ONE] = Relay()

    async def push(**_):  # the phone sends its new token while Apple refuses the old one
        link.records[ONE]["notify"] = entry(token="f" * 64)
        return "gone"

    relay.push = push
    tell(link)
    await link._send_notes()
    assert link.records[ONE]["notify"]["token"] == "f" * 64


@pytest.mark.asyncio
async def test_a_removed_phone_gets_no_note_that_was_waiting(link):
    link.records[ONE]["notify"] = entry()
    tell(link)
    await link._send_notes()
    del link.records[ONE]
    link.clients = {ONE: Relay()}
    await link._send_notes()
    assert link.clients[ONE].sent == [] and link._notes == {}


@pytest.mark.asyncio
async def test_a_slow_phone_does_not_hold_the_others_up(link):
    link.records[ONE]["notify"], link.records[TWO]["notify"] = entry(), entry(TWO)
    answered = asyncio.Event()
    slow, quick = Relay(), Relay()

    async def push(**_):
        await answered.wait()
        return "sent"

    slow.push = push
    link.clients = {ONE: slow, TWO: quick}
    tell(link)
    sending = asyncio.create_task(link._send_notes())
    while not quick.sent:
        await asyncio.sleep(0)
    answered.set()
    await sending


@pytest.mark.asyncio
async def test_no_log_line_or_event_has_the_text_the_token_or_the_key(link, caplog):
    caplog.set_level(logging.DEBUG)
    phone = as_phone(link, ONE)
    phone.put("/phonelink/notifications", json=entry())
    phone.put("/phonelink/notifications", json=entry(finished="secret-switch"))
    relay = Relay("limited", "gone")

    async def broken(**_):
        raise RuntimeError("private words " + entry()["token"])

    for client in (relay, SimpleNamespace(status=relay.status, push=broken)):
        link.records[ONE]["notify"] = entry()
        link.clients = {ONE: client}
        tell(link, "private words")
        await link._send_notes()
        link.now[0] += 30
        await link._send_notes()
    logged = caplog.text + json.dumps(link.event_log.snapshot())
    for private in ("private words", entry()["token"], entry()["key"], "secret-switch"):
        assert private not in logged


# --- in the engine -----------------------------------------------------------------------

@pytest_asyncio.fixture
async def running(tmp_path):
    link = PhoneLink(SimpleNamespace(), tmp_path / "running")
    await link.start()
    yield link
    await link.close()


@pytest.mark.asyncio
async def test_sessions_tell_the_link_only_while_it_runs(running, tmp_path):
    assert EngineSession("any", None).phone_notifier is running._notifier
    other = PhoneLink(SimpleNamespace(), tmp_path / "other")
    await other.close()  # a link that never ran leaves the running one alone
    assert EngineSession.phone_notifier is running._notifier
    await running.close()
    assert EngineSession.phone_notifier is None


@pytest.mark.asyncio
async def test_the_loop_sends_what_is_due_and_survives_a_failure(running, monkeypatch):
    sent, sleep = [], asyncio.sleep
    monkeypatch.setattr(phone_link_module.asyncio, "sleep", lambda _seconds: sleep(0))

    async def send_notes():
        sent.append(len(sent))
        if len(sent) == 1:
            raise RuntimeError("once")

    running._send_notes = send_notes
    while len(sent) < 3:
        await sleep(0)


@pytest.mark.parametrize("phone", [ONE, None])
def test_the_chat_page_says_who_sent_a_message_sent_it_now_or_took_it_back(link, monkeypatch, phone):
    told = []

    class Agent:
        async def call(self, method, params, timeout):
            return {
                "add_input": {"id": "web-1", "state": "queued"},
                "send_now": {"found": True, "accepted": True, "state": "started", "turn_id": "turn"},
                "cancel_queued_input": {"found": True, "cancelled": True},
                "room_reply": {"reply": "Hello"},
                "add_room_input": {"id": params.get("id"), "state": "started"},
            }[method.rpartition(".")[2]]

    chats = {name: SimpleNamespace(session_id=name, daemon=SimpleNamespace(rpc=Agent())) for name in ("chat", "other")}
    monkeypatch.setattr(stream, "get_session_registry", lambda: chats)
    monkeypatch.setattr(EngineSession, "phone_notifier", SimpleNamespace(
        person_acted=lambda chat, act: told.append((chat, act, phone_link_module.current_phone.get()))))
    page = as_phone(link, phone)
    assert page.post("/sessions/chat/inputs", json={"id": "web-1", "text": "Next"}).status_code == 202
    assert page.post("/sessions/chat/inputs/web-1/send-now").status_code == 202
    assert page.post("/sessions/chat/inputs/web-1/cancel").status_code == 200
    assert told == [("chat", "web-1", phone or "")] * 3

    room = {"text": "Hello", "room_peer": "other", "room_exchange": "exchange-" + "4" * 24}
    post = "web-room-" + "5" * 24 + "-" + "6" * 24
    assert page.post("/sessions/chat/inputs", json={"id": post, **room}).status_code == 202
    assert told.pop() == ("chat", post, phone or "")
    # The page passes the other agent's reply on by itself.
    assert page.post("/sessions/chat/inputs", json={"id": post + "-reply-1", **room}).status_code == 202
    assert len(told) == 3
