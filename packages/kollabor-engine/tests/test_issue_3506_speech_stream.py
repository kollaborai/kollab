"""The Engine's half of talking to the agent itself: words in, spoken lines out (#3506)."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from kollabor_engine import voice_control
from kollabor_engine.routes import voice as voice_routes
from kollabor_engine.voice_control import GREETING_INSTRUCTION, PROBLEM_LINE, spoken_sentences
from kollabor_engine.voice_runtime_host import RuntimeHostError
from test_voice_admission_rpc import daemon  # noqa: F401
from test_voice_livekit_runtime import client, ready_session, rig, transcript, wait_for  # noqa: F401

from kollabor.state.remote import ReloadNeededError
from kollabor_rpc.errors import RpcError, RpcMethodNotFound


@pytest.fixture
async def room(rig, monkeypatch):  # noqa: F811
    """A room that is ready, on an agent with voice settings."""
    monkeypatch.setattr(voice_control, "SPEECH_GAP_S", 0.05, raising=False)
    async with client(rig.app) as http:
        view = await ready_session(rig, http)
        rig.control.settings = SimpleNamespace(
            overlay=lambda agent: f"how {agent} talks", reasoning=lambda: "low"
        )
        rig.session.modes.clear()
        sid = view["voice_session_id"]

        def turn(text="hello there", **more):
            return http.post(f"/voice/sessions/{sid}/turns", json={**transcript(view, text), **more})

        def published(event):
            return [e["payload"] for e in rig.control.hub._streams[sid].ring if e["event"] == event]

        yield SimpleNamespace(
            sid=sid, view=view, http=http, turn=turn, published=published,
            control=rig.control, session=rig.session, app=rig.app,
        )  # fmt: skip
        rig.control.settings = None


def tell(room, *said):  # noqa: F811
    for queue in room.session.queues:
        for event in said:
            queue.put_nowait(event)


async def line(stream):
    return await asyncio.wait_for(anext(stream), 3)


# -- what the agent says -----------------------------------------------------------


async def test_what_the_agent_says_comes_down_the_stream_and_nothing_else_does(room):
    speech = await room.control.speech(room.sid)
    assert room.session.modes == [(True, "how lapis talks")]
    assert await line(speech) == {"busy": False}
    tell(
        room,
        {"type": "turn_start", "turn_id": "t1"},
        {"type": "token", "text": "Reading the log. "},
        {"type": "response", "text": "The build is green."},
        {"type": "message", "message_type": "assistant", "content": "The build is green."},
        {"type": "voice_say", "text": "It's **green**. See `ci.yml` for more."},
        {"type": "turn_complete", "turn_id": "t1"},
    )
    assert await line(speech) == {"busy": True}
    said = (await line(speech))["say"]
    assert said[0] == "It's green." and len(said) == 2
    assert await line(speech) == {"busy": False}
    [words] = room.published("voice.transcript")
    assert (words["speaker"], words["final"]) == ("assistant", True)
    assert words["spoken_text_chunk"] == " ".join(said)
    await speech.aclose()


def test_a_line_is_cut_into_sentences_and_a_line_of_marks_is_none():
    assert spoken_sentences("One. Two! Version 3.5 is out") == ["One.", "Two!", "Version three point five is out"]
    assert spoken_sentences("...") == spoken_sentences("  ") == spoken_sentences("**") == []


async def test_a_stream_that_opens_while_the_agent_works_says_so(room):
    room.session.running = {"t0"}
    speech = await room.control.speech(room.sid)
    assert await line(speech) == {"busy": True}
    tell(room, {"type": "turn_start", "turn_id": "t1"}, {"type": "turn_complete", "turn_id": "t0"})
    tell(room, {"type": "turn_complete", "turn_id": "t1"})
    assert await line(speech) == {"busy": False}  # only once both are done
    await speech.aclose()


async def test_a_quiet_stream_shows_that_it_lives(room, monkeypatch):
    monkeypatch.setattr(voice_control, "SPEECH_KEEPALIVE_S", 0.02)
    speech = await room.control.speech(room.sid)
    assert [await line(speech), await line(speech)] == [{"busy": False}, {}]
    await speech.aclose()


async def test_an_agent_at_work_with_nothing_to_say_does_not_look_gone(room, monkeypatch):
    """The worker hangs up on a stream that is silent for 45 s, whatever else the agent does."""
    monkeypatch.setattr(voice_control, "SPEECH_KEEPALIVE_S", 0.05)
    speech = await room.control.speech(room.sid)
    assert await line(speech) == {"busy": False}

    async def work():
        while True:
            tell(room, {"type": "tool_result", "name": "terminal"})
            await asyncio.sleep(0.005)

    working = asyncio.create_task(work())
    try:
        assert [await line(speech), await line(speech)] == [{}, {}]
    finally:
        working.cancel()
        await speech.aclose()


async def test_an_error_is_shown_and_said_and_the_stream_goes_on(room):
    speech = await room.control.speech(room.sid)
    await line(speech)
    tell(room, {"type": "error", "message": "key sk-secret refused", "retryable": True})
    assert await line(speech) == {"say": [PROBLEM_LINE]}
    [error] = room.published("voice.error")
    assert error["code"] == "provider_error" and error["retryable"] is True
    assert "sk-secret" not in json.dumps(error)
    tell(room, {"type": "voice_say", "text": "I am back."})
    assert await line(speech) == {"say": ["I am back."]}
    await speech.aclose()


async def test_an_agent_that_exits_ends_the_stream(room):
    speech = await room.control.speech(room.sid)
    await line(speech)
    tell(room, {"type": "daemon_closed"})
    with pytest.raises(StopAsyncIteration):
        await line(speech)
    [error] = room.published("voice.error")
    assert error["code"] == "runtime_unavailable" and error["retryable"] is True


# -- voice mode follows the stream ---------------------------------------------------


async def test_voice_mode_is_renewed_and_ends_with_the_stream(room, monkeypatch):
    monkeypatch.setattr(voice_control, "VOICE_MODE_RENEW_S", 0.02)
    speech = await room.control.speech(room.sid)
    await line(speech)
    await wait_for(lambda: len(room.session.modes) >= 3)
    assert set(room.session.modes) == {(True, "how lapis talks")}
    await speech.aclose()
    await wait_for(lambda: (False, "") in room.session.modes)
    ended = len(room.session.modes)
    await asyncio.sleep(0.1)
    assert len(room.session.modes) == ended and not room.session.queues


async def test_one_missed_renewal_does_not_end_the_stream(room, monkeypatch):
    monkeypatch.setattr(voice_control, "VOICE_MODE_RENEW_S", 0.02)
    speech = await room.control.speech(room.sid)
    await line(speech)
    works, calls = room.session.voice_mode, []

    async def flaky(on, style=""):
        calls.append(on)
        if len(calls) == 1:
            raise RpcError("client closed")
        await works(on, style)

    room.session.voice_mode = flaky
    await wait_for(lambda: len(calls) >= 3)
    tell(room, {"type": "voice_say", "text": "Still here."})
    assert await line(speech) == {"say": ["Still here."]}
    await speech.aclose()


@pytest.mark.parametrize("closes_first", [True, False])
async def test_a_worker_that_came_back_keeps_voice_mode_when_its_old_stream_closes(room, closes_first):
    old = await room.control.speech(room.sid)
    await line(old)
    if closes_first:
        await old.aclose()
    new = await room.control.speech(room.sid)
    await line(new)
    await old.aclose()
    await asyncio.sleep(0.15)  # longer than the worker has to come back
    assert (False, "") not in room.session.modes
    await new.aclose()
    await wait_for(lambda: (False, "") in room.session.modes)


async def test_a_stream_that_drops_for_a_moment_loses_nothing(room, monkeypatch):
    """A busy computer: the worker's connection breaks, and it is back a second later."""
    monkeypatch.setattr(voice_control, "SPEECH_GAP_S", 30, raising=False)
    old = await room.control.speech(room.sid)
    await line(old)
    await old.aclose()
    tell(room, {"type": "voice_say", "text": "Two files."}, {"type": "voice_say", "text": "Both are small."})
    new = await room.control.speech(room.sid)
    assert await line(new) == {"busy": False}
    assert [await line(new), await line(new)] == [{"say": ["Two files."]}, {"say": ["Both are small."]}]
    assert (False, "") not in room.session.modes and len(room.session.queues) == 1
    await new.aclose()


async def test_an_agent_that_restarted_meanwhile_starts_afresh(room, monkeypatch):
    monkeypatch.setattr(voice_control, "SPEECH_GAP_S", 30, raising=False)
    monkeypatch.setattr(voice_control, "VOICE_MODE_RENEW_S", 0.02)
    old = await room.control.speech(room.sid)
    await line(old)
    tell(room, {"type": "daemon_closed"})
    room.control._registry()["s1"] = back = type(room.session)()
    new = await room.control.speech(room.sid)
    assert await line(new) == {"busy": False}
    renewed = len(room.session.modes)
    for queue in back.queues:
        queue.put_nowait({"type": "voice_say", "text": "I am back."})
    assert await line(new) == {"say": ["I am back."]}
    await asyncio.sleep(0.1)
    assert len(room.session.modes) == renewed and not room.session.queues  # the old agent is let go
    await old.aclose()
    await new.aclose()


async def test_the_old_connection_takes_no_lines_from_the_new_one(room):
    old = await room.control.speech(room.sid)
    await line(old)
    waiting = asyncio.create_task(anext(old))  # nobody told the server yet that it is dead
    await asyncio.sleep(0)
    new = await room.control.speech(room.sid)
    await line(new)
    tell(room, {"type": "voice_say", "text": "Hello."})
    assert await line(new) == {"say": ["Hello."]}
    assert not waiting.done()
    waiting.cancel()
    await asyncio.gather(waiting, return_exceptions=True)
    await new.aclose()


@pytest.mark.parametrize("dropped", [True, False])
async def test_a_room_that_is_stopped_ends_voice_mode_at_once(room, monkeypatch, dropped):
    monkeypatch.setattr(voice_control, "SPEECH_GAP_S", 30, raising=False)
    monkeypatch.setattr(voice_control, "VOICE_MODE_RENEW_S", 0.02)
    speech = await room.control.speech(room.sid)
    await line(speech)
    if dropped:
        await speech.aclose()
    stopped = await room.http.request(
        "DELETE", f"/voice/sessions/{room.sid}",
        json={"generation": room.view["generation"], "reason": "user"},
    )  # fmt: skip
    assert stopped.status_code < 300, stopped.text
    await wait_for(lambda: (False, "") in room.session.modes)
    await asyncio.sleep(0.1)
    assert room.session.modes[-1] == (False, "") and not room.session.queues
    await speech.aclose()


async def test_a_response_that_never_starts_leaves_nothing_open(room):
    speech = await room.control.speech(room.sid)
    await speech.aclose()  # what the server does when the worker is gone already
    assert room.session.queues == []


async def test_the_route_streams_lines_of_json_until_the_worker_hangs_up(room):
    response = await voice_routes.worker_speech(SimpleNamespace(app=room.app), room.sid)
    assert response.media_type == "application/x-ndjson"
    lines = response.body_iterator
    assert json.loads(await line(lines)) == {"busy": False}
    tell(room, {"type": "voice_say", "text": "Café is open."})
    raw = await line(lines)
    assert raw == '{"say": ["Café is open."]}\n'
    await lines.aclose()
    await wait_for(lambda: not room.session.queues and (False, "") in room.session.modes)


@pytest.mark.parametrize(
    ("problem", "code", "retryable"),
    [
        (ReloadNeededError("Lapis was started by an older Kollab. Restart it."), "reload_needed", False),
        (RuntimeError("session s1 has no live daemon"), "session_busy", True),
        (RpcError("client closed"), "session_busy", True),
    ],
)
async def test_an_agent_that_cannot_listen_is_an_http_error(room, problem, code, retryable):
    async def refuse(on, style=""):
        raise problem

    room.session.voice_mode = refuse
    answer = await room.http.get(f"/voice/sessions/{room.sid}/speech")
    assert answer.status_code == 409
    assert (answer.json()["code"], answer.json()["retryable"]) == (code, retryable)
    assert room.session.queues == []
    assert (await room.http.get(f"/voice/sessions/{uuid4()}/speech")).status_code == 404


async def test_an_old_agent_says_so_when_the_mic_is_pressed(rig):  # noqa: F811
    async def refuse(on, style=""):
        assert on is None  # it only asks: nothing is switched on before the room is there
        raise ReloadNeededError("Lapis was started by an older Kollab. Restart it.")

    rig.session.voice_mode = refuse
    async with client(rig.app) as http:
        answer = await http.post("/sessions/s1/voice", json={})
    assert answer.status_code == 409 and answer.json()["code"] == "reload_needed"
    assert "older Kollab" in answer.text


async def test_voice_mode_reaches_the_agents_own_process(daemon):  # noqa: F811
    async def note():
        return await daemon.daemon.rpc.call("test.voice_note", {})

    await daemon.voice_mode(None)
    assert await note() == ""  # it only asked
    await daemon.voice_mode(True, "Plainly.")
    assert "How to talk: Plainly." in await note()
    await daemon.voice_mode(False)
    assert (await note()).startswith("Voice mode is off.")


async def test_an_agent_from_an_older_kollab_is_named(daemon):  # noqa: F811
    async def call(method, params, timeout=None):
        raise RpcMethodNotFound(method)

    daemon.agent, daemon.daemon.rpc = "lapis", SimpleNamespace(call=call)
    with pytest.raises(ReloadNeededError, match="lapis was started by an older Kollab"):
        await daemon.voice_mode(None)


# -- the user's words ----------------------------------------------------------------


async def test_the_words_carry_what_the_user_talked_over(room):
    await room.turn(talk_over=True, heard="The tests", missed="passed.")
    await room.turn("and the docs")
    over, clean = (sent[3] for sent in room.session.sent)
    assert over["voice_talk_over"] is True  # its yes never counts
    assert (over["voice_heard"], over["voice_missed"]) == ("The tests", "passed.")
    assert clean["voice_reasoning"] == "low" and clean["source"] == "livekit_voice"
    assert not {"voice_talk_over", "voice_heard", "voice_missed", "voice_hidden"} & set(clean)


async def test_a_long_line_that_was_talked_over_is_cut_around_the_place_it_stopped(room):
    await room.turn(talk_over=True, heard="a" * 5000 + "END", missed="START" + "b" * 5000)
    context = room.session.sent[0][3]
    assert context["voice_heard"].endswith("END") and context["voice_missed"].startswith("START")
    assert len(context["voice_heard"]) == len(context["voice_missed"]) == voice_control.MAX_NOTE_CHARS


async def test_a_greeting_is_a_hidden_instruction(room):
    answer = await room.turn("", kind="greeting")
    assert answer.json()["accepted"] is True
    message, _request, _thread, context = room.session.sent[0]
    assert message == GREETING_INSTRUCTION and context["voice_hidden"] is True
    assert room.published("voice.transcript") == []  # no user bubble for an instruction


async def test_an_agent_at_work_is_not_asked_to_greet(room):
    room.session.running = {"t1"}
    answer = await room.turn("", kind="greeting")
    assert answer.status_code == 200 and answer.json()["accepted"] is False
    assert room.session.sent == []


async def test_a_goodbye_turns_voice_off_and_never_reaches_the_agent(room):
    answer = await room.turn("Okay, goodbye.")
    assert answer.status_code == 200 and room.session.sent == []
    state = (await room.http.get(f"/voice/sessions/{room.sid}")).json()["state"]
    assert state in {"stopping", "stopped"}
    await wait_for(lambda: room.published("voice.state")[-1]["state"] == "stopped")


async def test_words_with_a_goodbye_in_them_go_to_the_agent(room):
    await room.turn("say goodbye to the old config file")
    assert [sent[0] for sent in room.session.sent] == ["say goodbye to the old config file"]


async def test_words_the_agent_refuses_answer_at_once(room):
    async def refuse(message, *, request_id, thread_id, origin_context):
        return {"accepted": False, "reason": "invalid voice admission capability"}

    room.session.send_message = refuse
    answer = await asyncio.wait_for(room.turn("hi"), 3)
    assert answer.status_code == 409 and answer.json()["code"] == "session_busy"
    assert room.published("voice.transcript") == []


async def test_the_words_of_another_room_are_refused(room):
    answer = await room.turn("hi", voice_session_id=str(uuid4()))
    assert answer.status_code == 409 and answer.json()["code"] == "target_mismatch"
    with pytest.raises(RuntimeHostError):
        await room.control.speech(str(uuid4()))


@pytest.fixture
def slow_end(room, monkeypatch):
    """The worker of a talk leaves only once the test says so."""
    leaves, stop = asyncio.Event(), room.control.runtime.stop_session

    async def slowly(*args):
        await leaves.wait()
        await stop(*args)

    monkeypatch.setattr(room.control.runtime, "stop_session", slowly)
    yield leaves
    leaves.set()


@pytest.mark.parametrize("already_gone", [True, False])
async def test_voice_on_again_keeps_voice_mode_when_the_last_room_ends(room, slow_end, already_gone):
    """Off and at once on again (#3642): the last room may end after the new one began."""
    room.control.settings = None
    old = await room.control.speech(room.sid)
    await line(old)
    await room.http.request(
        "DELETE", f"/voice/sessions/{room.sid}",
        json={"generation": room.view["generation"], "reason": "user"},
    )  # fmt: skip
    again = await ready_session(room, room.http)
    assert again["voice_session_id"] != room.sid
    if already_gone:
        slow_end.set()
        await wait_for(lambda: (False, "") in room.session.modes)
    new = await room.control.speech(again["voice_session_id"])
    assert await line(new) == {"busy": False}
    slow_end.set()
    await wait_for(lambda: room.control.host._sessions[room.sid].state == "stopped")
    await asyncio.sleep(0.05)
    assert room.session.modes[-1][0] is True  # the agent still knows that somebody listens
    await old.aclose()
    await new.aclose()
    await wait_for(lambda: room.session.modes[-1] == (False, ""))
