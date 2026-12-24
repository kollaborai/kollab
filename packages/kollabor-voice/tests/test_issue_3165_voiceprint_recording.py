"""Recording a voiceprint from a button (#3165): cancel, and the first model download."""

import asyncio
import time

import numpy as np
import pytest
from kollabor_voice.client import VoiceClient
from kollabor_voice.recorder import Frame
from kollabor_voice.speaker import SpeakerGate, model_id, save_voiceprint
from test_speaker_gate import (  # noqa: F401 - root and service are fixtures
    USER,
    Voices,
    claim,
    hear,
    records,
    root,
    service,
    speech,
    until,
)


@pytest.mark.asyncio
async def test_cancel_needs_no_lease_and_keeps_the_saved_voiceprint(service, root):  # noqa: F811
    client = VoiceClient(root)
    save_voiceprint(root, model_id(), USER, 31.0, 6)
    service.gate.reload()
    _, auth = await claim(client)
    await client.call("speaker_enroll", **auth)
    await hear(service, speech(4))
    assert service.gate.status()["enrollment"]["seconds"] == 4
    speaker = await client.call("speaker_cancel")
    assert speaker["enrollment"] is None
    assert speaker["voiceprint"]["seconds"] == 31.0
    assert (root / "voiceprint.json").exists()


@pytest.mark.asyncio
async def test_speech_waits_for_the_speaker_model_and_stays_from_the_agent(service, root):  # noqa: F811
    downloaded = asyncio.Event()
    loop = asyncio.get_running_loop()

    def prepare():
        asyncio.run_coroutine_threadsafe(downloaded.wait(), loop).result(5)
        service.gate.model, service.gate.state = Voices(), "ready"

    service.gate.model, service.gate.prepare = None, prepare
    client = VoiceClient(root)
    lease, auth = await claim(client)
    speaker = await client.call("speaker_enroll", **auth)
    assert speaker["state"] == "preparing"  # so no screen says "read this" yet
    await hear(service, speech(3))
    [early] = await records(client, lease, auth)
    assert early["speaker"] == "enrolling"  # the reading is not a request to the agent
    assert service.gate.status()["enrollment"]["seconds"] == 0
    downloaded.set()
    await until(lambda: service.gate.model is not None)
    await hear(service, speech(3))
    assert service.gate.status()["enrollment"]["seconds"] == 3


@pytest.mark.asyncio
async def test_a_busy_computer_does_not_lose_the_reading(service, root):  # noqa: F811
    client = VoiceClient(root)
    _, auth = await claim(client)
    await client.call("speaker_enroll", **auth)
    await hear(service, speech(4))
    service.owner["heartbeat"] -= 8  # the chat was frozen, then came back
    await asyncio.sleep(0.1)  # a few rounds of the watch that closes a lost chat
    assert (await client.call("heartbeat", **auth))["speaker"]["enrollment"]["seconds"] == 4
    service.owner["heartbeat"] -= 20  # the chat is gone: the microphone closes
    await until(lambda: service.owner is None)
    assert service.gate.enrollment is None


@pytest.mark.asyncio
async def test_status_names_the_agent_that_holds_voice(service, root):  # noqa: F811
    client = VoiceClient(root)
    assert (await client.call("status"))["owner_names"] == []
    _, auth = await claim(client)
    await client.call("hint", **auth, names=["Kollab", "lapis"])
    assert (await client.call("status"))["owner_names"] == ["Kollab", "lapis"]


@pytest.mark.asyncio
async def test_the_count_moves_during_a_long_sentence(service, root):  # noqa: F811
    client = VoiceClient(root)
    _, auth = await claim(client)
    await until(lambda: service.segmenter is not None)
    await client.call("speaker_enroll", **auth)
    for seq in range(100):  # 3 s without a pause, so no segment has ended yet
        service.consume_frame(Frame(seq, time.monotonic(), np.ones(480, np.float32)))
    count = (await client.call("status"))["speaker"]["enrollment"]["seconds"]
    assert count == pytest.approx(3, abs=0.1)
    service.submit(service.segmenter.flush())
    await service.segments.join()
    judged = (await client.call("status"))["speaker"]["enrollment"]["seconds"]
    assert judged == pytest.approx(3, abs=0.1), "each second counts once"
    assert service.gate.status(99)["enrollment"]["seconds"] == 30


def test_a_failed_model_ends_the_recording_and_says_why(root, monkeypatch):  # noqa: F811
    def unreachable(*_args):
        raise OSError("no connection")

    monkeypatch.setattr("kollabor_voice.assets.ensure_models", unreachable)
    gate = SpeakerGate(root)
    gate.enroll()
    with pytest.raises(OSError):
        gate.prepare()
    status = gate.status()
    assert status["enrollment"] is None and "no connection" in status["detail"]
    assert gate.judge(speech(3)) == {}  # speech reaches the agent again


@pytest.mark.asyncio
async def test_the_rest_of_the_reading_is_not_a_request(service, root):  # noqa: F811
    client = VoiceClient(root)
    lease, auth = await claim(client)
    await client.call("speaker_enroll", **auth)
    for _ in range(4):
        await hear(service, speech(8))
    assert service.gate.status()["voiceprint"]["seconds"] == 32
    # Still reading when it finished: this segment began before the voiceprint was saved.
    await hear(service, speech(5))
    service.gate.saved_at -= 60
    await hear(service, speech(5))
    lines = await records(client, lease, auth)
    assert [line.get("speaker") for line in lines] == ["enrolling"] * 5 + [None]
