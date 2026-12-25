"""Words said while the agent's voice starts reach it, and its own voice does not (#3506).

A browser needs a few seconds of the agent's voice to learn to cancel it. LiveKit hands the
transcriber silence meanwhile, so whatever the user says over the first line is lost.
"""

import asyncio

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("livekit.agents")

from kollabor_voice import livekit_worker as lw  # noqa: E402
from kollabor_voice.speech_adapter import SttEvent  # noqa: E402
from livekit import rtc  # noqa: E402
from livekit.agents import vad  # noqa: E402
from test_livekit_worker import (  # noqa: E402
    S1,
    S2,
    FakeAdapter,
    FakeAudioInput,
    FakeRoom,
    Rig,
    ScriptedVAD,
    events,
    run,
    until,
)

HELLO = "Hey! What do you want to talk about?"


class Microphone(FakeAudioInput):
    """It always hears something, so silence in what the transcriber gets was put there."""

    async def __anext__(self):
        await asyncio.sleep(0.01)
        return rtc.AudioFrame(np.full(160, 3000, np.int16).tobytes(), 16000, 1, 160)


class Room(FakeRoom):
    async def attach(self, session, agent):
        await super().attach(session, agent)
        session.input.audio = Microphone()


class Stream(vad.VADStream):
    async def _main_task(self):
        self.audio = []
        async for frame in self._input_ch:
            if isinstance(frame, rtc.AudioFrame):
                self.audio.append(frame)


class Ears(ScriptedVAD):
    """The end of an utterance carries the audio each stream was given since its start."""

    def stream(self):
        self.streams.append(Stream(self))
        return self.streams[-1]

    def emit(self, kind, seconds=0.0):
        for stream in self.streams:
            if kind == "start":
                stream.audio = []
            stream._event_ch.send_nowait(
                vad.VADEvent(
                    type=self.KINDS[kind], samples_index=0, timestamp=0.0, silence_duration=0.0,
                    speech_duration=seconds, probability=0.9, speaking=kind != "end",
                    frames=list(stream.audio) if kind == "end" else [],
                )  # fmt: skip
            )


class Transcriber(FakeAdapter):
    """Writes down only what it can hear."""

    async def transcribe(self, binding, frames):
        audio = np.concatenate([frame.samples async for frame in frames])
        self.heard.append(len(audio))
        words = self.utterances.pop(0)
        yield SttEvent("transcript", words if np.abs(audio).min() > 0 else "", "en", True, 42)


def first_seconds(scripts=(), tts_chunks=60):
    """A room whose user has not heard the agent's voice yet."""
    rig = Rig(scripts=scripts, echo=True)
    rig.adapter, rig.vad, rig.room = Transcriber(tts_chunks=tts_chunks), Ears(), Room()
    rig.room.order = rig.adapter.order
    return rig


async def speaks(rig, *lines):
    await rig.engine.send({"say": list(lines)})
    await until(lambda: rig.worker.agent_state == "speaking")


def test_words_said_over_the_first_line_reach_the_agent():
    async def scenario():
        async with first_seconds(scripts=[["Okay."]]) as rig:
            await speaks(rig, HELLO)
            rig.room.output.heard = "Hey! What do"
            await rig.say("can you look at the build")
            await until(lambda: "Okay." in rig.adapter.spoken)
        return rig

    rig = run(scenario())
    [body] = rig.engine.requests
    assert body["display_text"] == "can you look at the build"
    assert body["talk_over"] is True and body["heard"] == "Hey! What do"
    assert body["missed"] == "you want to talk about?"
    assert rig.room.output.cleared >= 1  # its line stopped for them


def test_the_agents_own_voice_neither_stops_it_nor_becomes_a_message():
    async def scenario():
        async with first_seconds(tts_chunks=30) as rig:
            await speaks(rig, HELLO, S2)
            await rig.say("hey what do you wanna talk about")
            await until(lambda: rig.adapter.heard)
            await until(lambda: rig.adapter.spoken == [HELLO, S2])
            await until(lambda: rig.worker.agent_state == "listening")
        return rig

    rig = run(scenario())
    assert rig.engine.requests == []
    assert rig.room.output.paused == rig.room.output.cleared == 0


def test_a_page_that_comes_back_has_not_heard_the_agent_yet(monkeypatch):
    """A reload opens a new microphone, whose browser learns the agent's voice again."""
    monkeypatch.setattr(lw, "ECHO_S", 0.05, raising=False)

    async def scenario():
        async with first_seconds(tts_chunks=5) as rig:
            await speaks(rig, S1)
            await until(lambda: rig.worker.agent_state == "listening")
            monkeypatch.setattr(lw, "ECHO_S", 30, raising=False)
            rig.adapter.tts_chunks = 30
            rig.room.join()
            await speaks(rig, S2)
            await rig.say("it is green")
            await until(lambda: rig.adapter.heard)
            await until(lambda: rig.worker.agent_state == "listening")
        return rig

    rig = run(scenario())
    assert [body.get("kind") for body in rig.engine.requests] == ["greeting"]
    assert rig.room.output.paused == rig.room.output.cleared == 0


def test_the_speaker_check_does_not_report_the_agents_own_voice():
    async def scenario():
        async with first_seconds(tts_chunks=30) as rig:

            async def other_voice(binding, frames):
                rig.adapter.heard.append(len([frame async for frame in frames]))
                yield SttEvent("speaker_rejected")

            rig.adapter.transcribe = other_voice
            await speaks(rig, HELLO)
            await rig.say("")
            await until(lambda: rig.adapter.heard)
            await until(lambda: rig.worker.agent_state == "listening")
            await rig.worker.drain()
            assert events(rig.poster, "voice.error") == []
            await rig.say("")  # over nothing: somebody was left out
            await until(lambda: events(rig.poster, "voice.error"))

    run(scenario())


def test_a_cough_pauses_the_line_once_the_first_seconds_are_over(monkeypatch):
    monkeypatch.setattr(lw, "ECHO_S", 0.05)

    async def scenario():
        async with first_seconds() as rig:
            await speaks(rig, HELLO)
            await until(lambda: not rig.worker.echoing)
            await rig.say("")  # speech, no words
            await until(lambda: rig.room.output.paused)

    run(scenario())


@pytest.mark.parametrize(
    ("heard", "echo"),
    [
        ("Hey, what do you want to talk about?", True),
        ("hey what did you wanna talk about", True),  # Parakeet mishears some of it
        ("want to talk", True),
        ("Hey, can you look at the build?", False),
        ("What do you think of the design?", False),
        ("Hey, what do you want to talk about? I want to fix the build and the docs.", False),
    ],
)
def test_the_agents_own_words(heard, echo):
    assert lw.echoes(heard, HELLO) is echo
