"""The room says what the agent says, and tells it what the user talked over (#3506)."""

import asyncio
import dataclasses
import re
from types import SimpleNamespace

import pytest

pytest.importorskip("numpy")
pytest.importorskip("livekit.agents")

from kollabor_voice import livekit_worker as lw  # noqa: E402
from test_livekit_worker import (  # noqa: E402
    CONFIG,
    S1,
    S2,
    FakeAdapter,
    FakeEngine,
    FakeRoom,
    Recorder,
    Rig,
    events,
    run,
    until,
)

ENGINE_ID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
S3 = "The deploy is next."


def playing(rig, *spoken):
    """The voice is a few frames into the last of these sentences."""
    return lambda: rig.adapter.spoken == list(spoken) and rig.room.output.frames >= 3


def stages(rig):
    return [e["payload"]["stage"] for e in events(rig.poster, "voice.metrics")]


# -- the user's words reach the agent, and its lines are said ---------------------


def test_spoken_words_reach_the_agent_and_its_line_is_said_sentence_by_sentence():
    async def scenario():
        async with Rig(scripts=[["wait", [S1, S2]]], tts_chunks=15) as rig:
            await rig.say("is the build green")
            await until(lambda: rig.worker.shown == "thinking")
            rig.engine.gate.set()
            await until(lambda: rig.adapter.spoken == [S1, S2])
            await until(lambda: "total_turn" in stages(rig))
        return rig

    rig = run(scenario())
    [body] = rig.engine.requests
    assert body["display_text"] == "is the build green" and body["speaker"] == "user"
    # the Engine's id rule (voice_types.VoiceSessionId) answers 422 to anything else
    assert ENGINE_ID.match(body["turn_id"]) and ENGINE_ID.match(body["transcript_id"])
    assert body["generation"] == 1 and body["voice_session_id"] == "room-1"
    assert body["language"] == "en" and "kind" not in body
    assert (body["talk_over"], body["heard"], body["missed"]) == (False, "", "")
    # one utterance, one STT stream
    assert len(rig.adapter.heard) == 1 and rig.adapter.heard[0] > 0
    assert stages(rig) == ["stt", "llm_first_token", "first_audio", "total_turn"]
    stt = events(rig.poster, "voice.metrics")[0]
    assert stt["payload"]["ms"] == 42 and stt["turn_id"] == body["turn_id"]
    states = [e["payload"]["state"] for e in events(rig.poster, "voice.state")]
    assert {"hearing", "thinking", "speaking"} <= set(states)


def test_the_room_shows_work_until_the_voice_starts():
    """The turn is over before the first sound: "Listening" there reads as no answer."""

    async def scenario():
        async with Rig(scripts=[[[S1], [S2]]], tts_chunks=15) as rig:
            await rig.say("is the build green")
            await until(lambda: rig.adapter.spoken == [S1, S2])
            await until(lambda: rig.worker.agent_state != "speaking" and rig.worker.shown == "listening")
            return [e["payload"]["state"] for e in events(rig.poster, "voice.state")]

    states = run(scenario())
    assert states[states.index("thinking"):] == ["thinking", "speaking", "thinking", "speaking", "listening"]


def test_a_line_the_agent_says_by_itself_is_said_too():
    async def scenario():
        async with Rig(tts_chunks=5) as rig:
            await rig.engine.send({"say": [S1]})
            await rig.engine.send({})  # the Engine's sign of life
            await rig.engine.send({"say": [S2]})
            await until(lambda: rig.adapter.spoken == [S1, S2])
            await rig.worker.drain()
        return rig

    rig = run(scenario())
    assert rig.engine.requests == [] and stages(rig) == []  # no words to time it from


def test_the_room_shows_that_the_agent_works_until_it_is_done():
    async def scenario():
        async with Rig(scripts=[[S1, "wait"]], tts_chunks=5) as rig:
            await rig.say("run the tests")
            await until(lambda: rig.adapter.spoken == [S1])
            await until(lambda: rig.worker.agent_state == "listening")
            await until(lambda: rig.worker.shown == "thinking")
            rig.engine.gate.set()
            await until(lambda: rig.worker.shown == "listening")

    run(scenario())


# -- talking over the agent -------------------------------------------------------


def test_talking_over_a_line_stops_it_and_the_agent_is_told_what_was_missed():
    async def scenario():
        async with Rig(scripts=[[[S1, S2], S3], ["Okay."]]) as rig:
            await rig.say("is the build green")
            await until(playing(rig, S1))
            rig.room.output.heard = "Checking the"
            await rig.say("wait what about the docs")
            await until(lambda: "Okay." in rig.adapter.spoken)
        return rig

    rig = run(scenario())
    assert rig.room.output.paused >= 1 and rig.room.output.cleared >= 1
    assert rig.adapter.spoken == [S1, "Okay."]  # not its rest, nor the line behind it
    first, second = rig.engine.requests
    assert first["talk_over"] is False
    assert second["display_text"] == "wait what about the docs"
    assert second["talk_over"] is True and second["heard"] == "Checking the"
    assert second["missed"] == f"build now. {S2} {S3}"


def test_the_agent_is_told_once():
    async def scenario():
        async with Rig(scripts=[[S1], [], ["Okay."]]) as rig:
            await rig.say("is the build green")
            await until(playing(rig, S1))
            rig.room.output.heard = "Checking"
            await rig.say("hold on")
            await until(lambda: len(rig.engine.requests) == 2)
            await rig.say("what did you say")
            await until(lambda: "Okay." in rig.adapter.spoken)
        return rig

    third = run(scenario()).engine.requests[2]
    assert (third["talk_over"], third["heard"], third["missed"]) == (False, "", "")


def test_a_line_that_comes_while_the_user_talks_waits_for_them():
    """It was not heard, so the words they said are no answer to it."""

    async def scenario():
        async with Rig(scripts=[["Okay."]]) as rig:
            rig.vad.emit("start")
            rig.vad.emit("inference", 0.8)
            await until(lambda: rig.worker.user_speaking)
            await rig.engine.send({"say": ["Shall I delete it?"]})
            await until(lambda: rig.worker.unheard)
            await asyncio.sleep(0.2)
            assert rig.adapter.spoken == []
            rig.adapter.utterances.append("yes please")
            rig.vad.emit("end", 0.8)
            await until(lambda: rig.adapter.spoken == ["Okay."])
        return rig

    [body] = run(scenario()).engine.requests
    assert body["display_text"] == "yes please" and body["talk_over"] is True
    assert (body["heard"], body["missed"]) == ("", "Shall I delete it?")


def test_a_line_that_comes_during_a_cough_is_said_after_it():
    async def scenario():
        async with Rig(tts_chunks=5) as rig:
            rig.vad.emit("start")
            rig.vad.emit("inference", 0.8)
            await until(lambda: rig.worker.user_speaking)
            await rig.engine.send({"say": [S1]})
            rig.adapter.utterances.append("")  # no words in it
            rig.vad.emit("end", 0.8)
            await until(lambda: rig.adapter.spoken == [S1])
        return rig

    assert run(scenario()).engine.requests == []


def test_words_after_a_line_are_no_talk_over():
    async def scenario():
        async with Rig(scripts=[["Shall I?"], ["Sure."]], tts_chunks=5) as rig:
            await rig.say("fix the build")
            await until(lambda: rig.adapter.spoken == ["Shall I?"])
            await until(lambda: rig.worker.shown == "listening")
            await rig.say("yes do it")
            await until(lambda: rig.adapter.spoken == ["Shall I?", "Sure."])
        return rig

    assert not any(body["talk_over"] for body in run(scenario()).engine.requests)


class Sent:
    """AgentClient stand-in that keeps what was sent."""

    def __init__(self):
        self.bodies = []

    async def send(self, body):
        self.bodies.append(body)


def alone(kollab, poster=None):
    """A worker with no room behind it, whose agent is there."""
    worker = lw.Worker(CONFIG, FakeRoom(), FakeAdapter(), poster or Recorder(), kollab)
    worker.listening.set()
    return worker


def test_only_words_that_start_over_a_line_are_a_talk_over():
    speaking, listening = SimpleNamespace(new_state="speaking"), SimpleNamespace(new_state="listening")

    async def scenario():
        kollab = Sent()
        worker = alone(kollab)
        worker._agent_state(speaking)
        worker._user_state(speaking)  # also in the first seconds, when LiveKit lets the line play on
        await worker.user_said("yeah")
        worker._agent_state(listening)
        worker._user_state(speaking)
        await worker.user_said("yes")
        worker._agent_state(speaking)
        worker._user_state(speaking)
        worker._no_words()  # that was a cough
        await worker.user_said("yes")
        return [body["talk_over"] for body in kollab.bodies]

    assert run(scenario()) == [True, False, False]


@pytest.mark.parametrize(
    ("handle", "told"),
    [
        (None, ("", f"{S1} {S2}")),  # it never started
        (SimpleNamespace(done=lambda: False), ("", f"{S1} {S2}")),
        (SimpleNamespace(done=lambda: True, interrupted=False), (f"{S1} {S2}", "")),
        (SimpleNamespace(done=lambda: True, interrupted=True, chat_items=[]), ("", f"{S1} {S2}")),
        (
            SimpleNamespace(
                done=lambda: True,
                interrupted=True,
                chat_items=[SimpleNamespace(type="message", text_content=f"{S1} It ")],
            ),
            (f"{S1} It", "is green."),
        ),
    ],
)
def test_what_was_heard_of_a_line(handle, told):
    assert lw.Line([S1, S2], handle).split() == told


# -- when something is in the way -------------------------------------------------


def test_words_never_wait_for_the_events_ahead_of_them():
    """States and metrics ride their own queue: an Engine slow on them holds no words up."""

    async def scenario():
        gate, kollab = asyncio.Event(), Sent()

        class Poster(Recorder):
            async def post(self, path, body):
                await gate.wait()  # the Engine has not answered the events yet
                return await super().post(path, body)

        worker = alone(kollab, Poster())
        worker._show()  # "listening"
        worker.stt_ms = 120
        await asyncio.wait_for(worker.user_said("what about now"), 1)
        gate.set()
        await worker.drain()
        return [b["display_text"] for b in kollab.bodies], [
            b["payload"].get("stage") for _, b in worker.poster.posts
        ]

    assert run(scenario()) == (["what about now"], [None, "stt"])


def test_a_refused_turn_shows_the_engines_reason_and_the_next_one_goes_through():
    async def scenario():
        async with Rig(scripts=[(409, "Lapis was started by an older Kollab."), ["Okay."]]) as rig:
            await rig.say("hello")
            await until(lambda: events(rig.poster, "voice.error"))
            await rig.say("hello again")
            await until(lambda: rig.adapter.spoken == ["Okay."])
        return rig

    rig = run(scenario())
    [error] = events(rig.poster, "voice.error")
    assert error["turn_id"] == rig.engine.requests[0]["turn_id"]
    assert error["payload"] == {
        "code": "turn_rejected",
        "message": "The Engine refused the turn (409): Lapis was started by an older Kollab.",
        "retryable": False,
    }


def test_the_room_hears_the_agent_again_after_its_line_broke(monkeypatch):
    monkeypatch.setattr(lw, "RECONNECT_S", 0.05)

    async def scenario():
        async with Rig(scripts=[["wait"]], tts_chunks=5) as rig:
            await rig.say("run the tests")
            await until(lambda: rig.worker.shown == "thinking")
            rig.engine.drop()
            await until(lambda: rig.engine.opened == 2 and rig.engine.streams)
            await rig.engine.send({"say": [S1]})
            await until(lambda: rig.adapter.spoken == [S1])
        return rig

    assert not events(run(scenario()).poster, "voice.error")


def test_a_user_who_talks_to_an_agent_that_is_gone_is_told(monkeypatch):
    monkeypatch.setattr(lw, "RECONNECT_S", 0.05)
    monkeypatch.setattr(lw, "AGENT_AWAY_S", 0.2)

    async def scenario():
        async with Rig(scripts=[["Okay."]], tts_chunks=5) as rig:
            rig.engine.away = True
            rig.engine.drop()
            await until(lambda: not rig.worker.listening.is_set())
            await rig.say("anyone there")
            await until(lambda: events(rig.poster, "voice.error"))
            assert rig.engine.requests == []
            rig.engine.away = False  # it is back
            await until(rig.worker.listening.is_set)
            await rig.say("and now")
            await until(lambda: rig.adapter.spoken == ["Okay."])
        return rig

    [error] = events(run(scenario()).poster, "voice.error")
    assert error["payload"]["code"] == "agent_away" and error["payload"]["retryable"]


def test_the_agents_line_ends_when_the_reader_goes_and_reports_a_silent_engine(monkeypatch):
    monkeypatch.setattr(lw, "SPEECH_SILENT_S", 0.2)

    async def scenario():
        engine = FakeEngine()
        await engine.start()
        client = lw.AgentClient(dataclasses.replace(CONFIG, engine_url=engine.url))
        seen = []
        with pytest.raises(lw.EngineError) as silent:
            async for item in client.speech():
                seen.append(item)
        await until(lambda: not engine.streams)
        await client.close()
        await engine.stop()
        return seen, silent.value

    seen, silent = run(scenario())
    assert seen == [{"busy": False}]
    assert silent.code == "engine_unreachable" and silent.retryable
