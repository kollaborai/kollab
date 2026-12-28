"""When a paired phone hears about a chat: the rules of #3534, through a real session's events."""

import asyncio
import base64
import json
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from kollabor_engine import phone_notify
from kollabor_engine.phone_notify import PhoneNotifier, chat_title, first_sentence, seal
from kollabor_engine.session import EngineSession
from kollabor_engine.session_context import current_phone


@contextmanager
def on_phone():
    token = current_phone.set("phone-one")
    try:
        yield
    finally:
        current_phone.reset(token)


class Chat:
    """One engine session over a scripted agent."""

    def __init__(self, notifier, name):
        self.notifier = notifier
        self.events = asyncio.Queue()
        self.rows = []
        self.accepts = True

        async def get_conversation(**_):
            return {"messages": list(self.rows)}

        async def send_message(content, **kwargs):
            return {"accepted": True, "request_id": kwargs["request_id"]}

        async def send_message_batch(messages, **_):
            return {"accepted": True, "results": [{"accepted": True} for _ in messages]}

        async def done(*_, **__):
            return {"cancelled": True, "admitted": True, "ok": self.accepts}

        self.session = EngineSession(session_id=name, profile=None)
        self.session.daemon = SimpleNamespace(
            alive=True, identity="lapis", agent_name="lapis", pid=0,
            state=SimpleNamespace(
                get_conversation=get_conversation, send_message=send_message,
                send_message_batch=send_message_batch, cancel_current_request=done,
            ),
            rpc=SimpleNamespace(call=done),
            subscribe=lambda: self.events, unsubscribe=lambda _: None,
            mark_cancelled=lambda: None, fan_out=lambda _: None,
        )
        self.tracker = asyncio.create_task(self.session._track_events())

    async def event(self, kind, **fields):
        """The agent says something; return once the session has worked it in."""
        await self.events.put({"type": kind, **fields})
        while not self.events.empty() or self.session._turn_completion_tasks:
            await asyncio.sleep(0.001)
        await asyncio.sleep(0)

    async def send(self, act):
        await self.session.send_message("Do it", request_id=act)

    async def finish(self, *acts, answer="Fixed the login test.", **fields):
        self.rows += [{"role": "user", "content": "Do it"}, {"role": "assistant", "content": answer}]
        fields.setdefault("stop_reason", "end_turn")
        await self.event("turn_complete", request_id=(acts or (None,))[0], request_ids=list(acts), **fields)

    async def ask(self, command="npm install", tool="tool-1", prompt="prompt-1"):
        await self.event("permission_request", tool_id=tool, permission_id=prompt, tool_name="terminal",
                         details={"command": command, "tool_id": tool, "permission_id": prompt})

    def due(self):
        return [(session.session_id, kind, text) for session, kind, text, _approval in self.notifier.due()]


@pytest_asyncio.fixture
async def world(monkeypatch):
    now = [1_000_000.0]
    notifier = PhoneNotifier(clock=lambda: now[0])
    monkeypatch.setattr(EngineSession, "phone_notifier", notifier)
    chats = []

    def chat(name="chat"):
        chats.append(Chat(notifier, name))
        return chats[-1]

    def later(seconds):
        now[0] += seconds

    yield SimpleNamespace(chat=chat, later=later, now=now)
    for each in chats:
        each.tracker.cancel()
    await asyncio.gather(*(each.tracker for each in chats), return_exceptions=True)


FINISHED = ("chat", "finished", "Fixed the login test.")
ASKS = ("chat", "approval", "npm install")


# --- a finished turn ---------------------------------------------------------

@pytest.mark.asyncio
async def test_a_turn_from_a_phone_is_told_when_it_ends(world):
    chat = world.chat()
    with on_phone():
        await chat.send("one")
    await chat.finish("one")
    assert chat.due() == [FINISHED]
    assert chat.due() == []


@pytest.mark.asyncio
@pytest.mark.parametrize(("away", "told"), [(119, []), (120, [FINISHED])])
async def test_a_turn_from_the_computer_is_told_once_nobody_was_there_for_two_minutes(world, away, told):
    chat = world.chat()
    await chat.send("one")
    world.later(away)
    await chat.finish("one")
    assert chat.due() == told


@pytest.mark.asyncio
@pytest.mark.parametrize("act", ["send", "send_now", "approve", "stop", "stop_owned"])
async def test_anything_a_person_does_at_the_computer_holds_its_turns_back(world, act):
    chat, other = world.chat(), world.chat("other")
    await chat.send("one")
    world.later(600)

    async def do():
        if act == "send":
            await other.send("two")
        elif act == "send_now":
            await other.session.send_message_batch(
                [{"content": "Now", "request_id": "two"}], expected_active_request_ids=())
        elif act == "approve":
            await other.session.resolve_permission("tool", "approve", permission_id="prompt")
        elif act == "stop":
            other.session.cancel_turn()
        else:
            await other.session.cancel_owned_turn("two")

    with on_phone():
        await do()  # somebody on a phone is not at the computer
    await chat.finish("one")
    assert chat.due() == [FINISHED]

    await chat.send("three")
    world.later(600)
    await do()
    await chat.finish("three")
    assert chat.due() == []


@pytest.mark.asyncio
async def test_a_message_typed_in_a_terminal_counts_from_the_moment_it_was_typed(world):
    chat = world.chat()
    typed = datetime.fromtimestamp(world.now[0], timezone.utc).isoformat().replace("+00:00", "Z")
    world.later(300)  # it waited behind another turn
    await chat.event("user_message", request_id="one", operator_inputs=[
        {"source": "user", "timestamp": typed, "text": "Do it", "request_id": "one"}])
    await chat.finish("one")
    assert chat.due() == [FINISHED]

    typed = datetime.fromtimestamp(world.now[0], timezone.utc).isoformat().replace("+00:00", "Z")
    world.later(60)
    await chat.event("user_message", request_id="two", operator_inputs=[
        {"source": "hub_attachment", "timestamp": typed, "text": "Again"}])
    world.later(59)
    await chat.finish("two")
    assert chat.due() == []


@pytest.mark.asyncio
async def test_an_approval_or_a_stop_in_the_terminal_is_somebody_at_the_computer(world):
    chat, other = world.chat(), world.chat("other")
    for happens in (
        lambda: other.event("permission_granted", tool_id="tool", permission_id="prompt"),
        lambda: other.finish("elsewhere", stop_reason="cancelled"),
    ):
        await chat.send("one")
        world.later(600)
        await happens()
        world.later(119)
        await chat.finish("one")
        assert chat.due() == []


@pytest.mark.asyncio
async def test_a_turn_that_makes_room_for_a_waiting_message_is_nobody_at_the_computer(world):
    chat, other = world.chat(), world.chat("other")
    await chat.send("one")
    world.later(600)
    await other.finish("elsewhere", stop_reason="interrupted")
    await chat.finish("one")
    assert chat.due() == [FINISHED]


@pytest.mark.asyncio
async def test_what_a_phone_approves_or_stops_is_nobody_at_the_computer(world):
    chat, other = world.chat(), world.chat("other")
    await chat.send("one")
    world.later(600)
    with on_phone():
        await other.session.resolve_permission("tool", "approve", permission_id="prompt")
        other.session.cancel_turn()
    await other.event("permission_granted", tool_id="tool", permission_id="prompt")
    await other.finish("elsewhere", stop_reason="cancelled")
    await chat.finish("one")
    assert chat.due() == [FINISHED]


@pytest.mark.asyncio
@pytest.mark.parametrize("fields", [
    {"request_id": "hub-message"},  # another agent wrote it
    {"turn_id": "goal-attempt"},  # a goal went on, or a schedule fired
])
async def test_a_turn_no_person_started_is_never_told(world, fields):
    chat = world.chat()
    world.later(600)
    await chat.event("user_message", text="Status?", **fields)
    await chat.event("turn_complete", stop_reason="end_turn", **fields)
    assert chat.due() == []


@pytest.mark.asyncio
async def test_a_voice_turn_is_never_told(world, monkeypatch):
    monkeypatch.setattr("kollabor_engine.session.validate_voice_admission_context", lambda _: True)
    chat = world.chat()
    with on_phone():
        await chat.session.send_message("Hi", request_id="said", origin_context={"source": "livekit_voice"})
    await chat.event("user_message", request_id="said", operator_inputs=[
        {"source": "state_rpc", "timestamp": "2026-12-25T18:00:00Z", "text": "Hi", "request_id": "said"}])
    world.later(600)
    await chat.finish("said")
    assert chat.due() == []


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["cancelled", "interrupted", "error", "refusal", None])
async def test_a_stopped_or_failed_turn_is_never_told(world, reason):
    chat = world.chat()
    with on_phone():
        await chat.send("one")
    await chat.finish("one", stop_reason=reason)
    assert chat.due() == []


@pytest.mark.asyncio
async def test_a_turn_with_an_error_event_is_never_told(world):
    chat = world.chat()
    with on_phone():
        await chat.send("one")
    await chat.event("error", message="the provider refused")
    await chat.finish("one")
    assert chat.due() == []


@pytest.mark.asyncio
async def test_a_message_that_joins_a_running_turn_makes_it_the_phones(world):
    chat = world.chat()
    await chat.send("computer")
    with on_phone():
        await chat.send("phone")
    await chat.finish("computer", "phone")
    assert chat.due() == [FINISHED]


@pytest.mark.asyncio
async def test_a_send_that_is_cut_off_still_counts(world):
    """The phone locks while the computer's answer to its send is on the way."""
    chat = world.chat()
    chat.session.daemon.state.send_message = lambda *_, **__: asyncio.sleep(3600)
    with on_phone():
        send = asyncio.create_task(chat.send("one"))
        await asyncio.sleep(0)
    send.cancel()
    await asyncio.gather(send, return_exceptions=True)
    await chat.finish("one")
    assert chat.due() == [FINISHED]


@pytest.mark.asyncio
async def test_an_answer_the_computer_could_not_read_is_left_out(world):
    chat = world.chat()
    with on_phone():
        await chat.send("one")
        await chat.finish("one", answer="The first answer.")
        chat.due()
        world.later(60)
        await chat.send("two")

    async def busy(**_):
        raise RuntimeError("busy")

    chat.session.daemon.state.get_conversation = busy
    await chat.finish("two", answer="The second answer.")
    assert chat.due() == [("chat", "finished", "")]


# --- an approval ---------------------------------------------------------------

@pytest.mark.asyncio
async def test_an_approval_is_told_after_ten_seconds_whoever_started_the_turn(world):
    chat = world.chat()
    await chat.ask()
    world.later(9)
    assert chat.due() == []
    await chat.event("permission_parked", tool_id="tool-1", permission_id="prompt-1")  # still open
    world.later(1)
    assert chat.due() == [ASKS]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "answer", ["permission_granted", "permission_denied", "permission_cancelled", "closed", "here"])
async def test_an_approval_answered_in_time_is_never_told(world, answer):
    chat = world.chat()
    await chat.ask()
    if answer == "here":
        await chat.session.resolve_permission("tool-1", "approve", permission_id="prompt-1")
    elif answer == "closed":
        await chat.event("daemon_closed")
    else:
        await chat.event(answer, tool_id="tool-1", permission_id="prompt-1")
    world.later(10)
    assert chat.due() == []


@pytest.mark.asyncio
@pytest.mark.parametrize(("details", "text"), [
    ({"command": "npm   install\nnpm test"}, "npm install npm test"),
    ({"command": ["git", "push"]}, "git push"),
    ({"file_path": "shop/checkout.py"}, "shop/checkout.py"),
    ({"title": "Edit checkout.py"}, "Edit checkout.py"),
    ({}, "search_graph"),
])
async def test_an_approval_says_what_it_is_for(world, details, text):
    chat = world.chat()
    await chat.event("permission_request", tool_id="t", permission_id="p", tool_name="search_graph", details=details)
    world.later(10)
    assert chat.due() == [("chat", "approval", text)]


# --- one note at a time ----------------------------------------------------------

@pytest.mark.asyncio
async def test_one_note_in_thirty_seconds_and_the_newest_wins(world):
    chat, other = world.chat(), world.chat("other")
    with on_phone():
        for act in ("one", "two", "three", "elsewhere"):
            await (other if act == "elsewhere" else chat).send(act)
    await chat.finish("one", answer="First.")
    assert chat.due() == [("chat", "finished", "First.")]
    world.later(5)
    await chat.finish("two", answer="Second.")
    await chat.finish("three", answer="Third.")
    await other.finish("elsewhere", answer="Elsewhere.")
    assert chat.due() == [("other", "finished", "Elsewhere.")]  # another chat does not wait
    world.later(24)
    assert chat.due() == []
    world.later(1)
    assert chat.due() == [("chat", "finished", "Third.")]


@pytest.mark.asyncio
async def test_an_approval_that_waited_behind_another_note_must_still_be_open(world):
    chat = world.chat()
    with on_phone():
        await chat.send("one")
    await chat.finish("one")
    assert chat.due() == [FINISHED]
    await chat.ask()
    world.later(15)
    assert chat.due() == []
    await chat.event("permission_granted", tool_id="tool-1", permission_id="prompt-1")
    world.later(15)
    assert chat.due() == []


def test_the_notifier_forgets_old_messages():
    notifier = PhoneNotifier()
    for number in range(phone_notify._KNOWN_ACTS + 50):
        notifier.person_acted("chat", f"send-{number}")
    assert len(notifier._from_phone) == phone_notify._KNOWN_ACTS


# --- what it says -------------------------------------------------------------------

@pytest.mark.parametrize(("answer", "text"), [
    ("Fixed the login test. It was the clock.", "Fixed the login test."),
    ("**Done!** I fixed `test_login_page` in [checkout.py](shop/checkout.py).", "Done!"),
    ("I fixed `test_login_page` in [checkout.py](shop/checkout.py). Next?",
     "I fixed test_login_page in checkout.py."),
    ("## Summary\n\nThe *slow* query\nis gone. More below.", "The slow query is gone."),
    ("I changed three things:\n- the clock\n- the test", "I changed three things:"),
    ("1. Open the page", "Open the page"),
    ("## All tests pass", "All tests pass"),
    ("```\nnpm test\n```\nAll green.", "All green."),
    ("```\nnpm test", ""),
    ("Updated kollab to 0.35.1, e.g. for the clock. Restart it.", "Updated kollab to 0.35.1, e.g. for the clock."),
    ("Done. next sentence contains private details.", "Done."),
    ("Login is fixed… The account was also reset.", "Login is fixed…"),
    ("Is it 2 * 3 * 4 or snake_case_name?", "Is it 2 * 3 * 4 or snake_case_name?"),
    ("", ""),
])
def test_the_first_sentence(answer, text):
    assert first_sentence(answer) == text


def test_a_long_sentence_is_cut_at_150_characters():
    text = first_sentence("word " * 100)
    assert len(text) <= 150 and text.endswith("word…")


@pytest.mark.asyncio
async def test_the_title_is_the_name_the_sidebar_shows(world, monkeypatch):
    chat = world.chat()
    assert chat_title(chat.session) == "Lapis"
    chat.session.daemon.identity = "night-owl-2"
    monkeypatch.setattr("kollabor_engine.routes.agents.persona_in", lambda name, folder: {})
    assert chat_title(chat.session) == "Night Owl 2"
    monkeypatch.setattr("kollabor_engine.routes.agents.persona_in", lambda name, folder: {"display_name": "Maya L"})
    assert chat_title(chat.session) == "Maya L"


# --- sealing ---------------------------------------------------------------------------

EXAMPLE_KEY = bytes(range(32))
EXAMPLE_NONCE = bytes(range(12))
EXAMPLE_NOTE = {
    "title": "Lapis", "body": "Finished: Fixed the login test.", "session": "sess_1", "kind": "finished",
}


def test_the_example_in_the_docs_is_what_seal_makes():
    sealed = seal(EXAMPLE_KEY, EXAMPLE_NOTE, EXAMPLE_NONCE)
    docs = Path(__file__).parents[3] / "docs/features/phone-access.md"
    assert f"\n{sealed}\n" in docs.read_text(encoding="utf-8")
    raw = base64.b64decode(sealed)
    assert json.loads(AESGCM(EXAMPLE_KEY).decrypt(raw[:12], raw[12:], None)) == {"v": 1, **EXAMPLE_NOTE}


def test_every_note_is_sealed_with_its_own_nonce_and_fits():
    longest = {"title": "🦉" * 80, "body": "Needs approval: " + "🦉" * 150, "session": "s" * 128, "kind": "approval"}
    first, second = seal(EXAMPLE_KEY, longest), seal(EXAMPLE_KEY, longest)
    assert first != second
    assert len(base64.b64decode(first)) - 12 - 16 <= 2000
    broken = {**longest, "body": "\ud83d and \x1b[31m"}  # half an emoji and a terminal color
    raw = base64.b64decode(seal(EXAMPLE_KEY, broken))
    assert json.loads(AESGCM(EXAMPLE_KEY).decrypt(raw[:12], raw[12:], None))["body"].endswith("\x1b[31m")
