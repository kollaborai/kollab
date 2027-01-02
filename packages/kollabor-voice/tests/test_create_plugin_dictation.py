"""Words for a text field: a page sends what its own microphone heard and gets the text back."""

import asyncio
import base64

import pytest

np = pytest.importorskip("numpy", reason="Run voice service checks with the audio runtime")

from kollabor_voice.client import VoiceClient  # noqa: E402
from kollabor_voice.control import VoiceError  # noqa: E402
from test_speaker_gate import claim, root, service, until  # noqa: E402, F401 - root and service are fixtures


def sound(seconds, value=16000):
    return base64.b64encode(np.full(int(16000 * seconds), value, "<i2").tobytes()).decode()


@pytest.fixture
def heard(service):  # noqa: F811
    """What the speech model gets: its answer is how many seconds that was."""
    lengths = []

    def transcribe(audio, names=()):
        lengths.append(len(audio) / 16000)
        return f" {len(audio) / 16000:g}s ", None

    service.stt.transcribe = transcribe
    return lengths


async def say(client, seconds, id="one"):
    for part in range(int(seconds / 2)):
        said = await client.call("dictate", sound=sound(2), id=id, last=part == int(seconds / 2) - 1)
    return said


@pytest.mark.asyncio
async def test_the_words_come_with_the_last_part_and_nothing_is_kept(service, root, heard):  # noqa: F811
    client = VoiceClient(root)
    assert await client.call("dictate", sound=sound(2), id="one", last=False) == {"text": None}
    said = await say(client, 18)
    assert max(heard) <= 8.1, "the speech model gets no more than it is made for"
    assert sum(heard) == pytest.approx(20, abs=0.1) and said["text"] == " ".join(f"{length:g}s" for length in heard)
    assert service.owner is None and service.recorder is None, "no microphone opens on this computer"
    assert not service.dictations and service.transcript.seq == 0 and not list(root.rglob("*.wav"))


@pytest.mark.asyncio
async def test_two_fields_do_not_mix_and_a_talk_goes_on(service, root, heard):  # noqa: F811
    client = VoiceClient(root)
    await claim(client)
    await client.call("dictate", sound=sound(2), id="one", last=False)
    assert (await client.call("dictate", sound=sound(1), id="two", last=True))["text"] == "1s"
    assert (await client.call("dictate", sound=sound(1), id="one", last=True))["text"] == "3s"
    assert service.owner is not None


@pytest.mark.asyncio
async def test_a_page_that_went_away_leaves_no_sound(service, root, heard, monkeypatch):  # noqa: F811
    client = VoiceClient(root)
    for id in "abcd":
        await client.call("dictate", sound=sound(1), id=id, last=False)
    with pytest.raises(VoiceError, match="something else"):
        await client.call("dictate", sound=sound(1), id="e", last=False)
    monkeypatch.setattr("kollabor_voice.service.READING_SILENT_S", 0.05)
    await until(lambda: not service.dictations)
    await asyncio.sleep(0)


@pytest.mark.asyncio
async def test_what_is_no_sound_is_refused(service, root, heard):  # noqa: F811
    client = VoiceClient(root)
    for junk in ("%%%", base64.b64encode(b"odd").decode(), sound(3)):
        with pytest.raises(VoiceError):
            await client.call("dictate", sound=junk, id="one", last=True)
    assert not heard


@pytest.mark.asyncio
async def test_the_models_leave_when_nobody_talks_into_a_field_any_more(service, root, heard, monkeypatch):  # noqa: F811
    client = VoiceClient(root)
    monkeypatch.setattr("kollabor_voice.service.DICTATION_IDLE_S", 0.3)
    await asyncio.sleep(0.5)
    assert not service.shutdown.is_set(), "a service that waits for a talk stays"
    # Somebody pressed the button and then said nothing: that is a use too.
    assert await client.call("dictate", sound="", id="one", last=True) == {"text": ""}
    assert not service.shutdown.is_set() and not heard
    await until(service.shutdown.is_set)
    assert not (root / "setup.json").exists(), "whoever talks next starts it again"


@pytest.mark.asyncio
async def test_a_talk_keeps_the_models(service, root, heard, monkeypatch):  # noqa: F811
    client = VoiceClient(root)
    monkeypatch.setattr("kollabor_voice.service.DICTATION_IDLE_S", 0.2)
    _, lease = await claim(client)
    await client.call("dictate", sound=sound(1), id="one", last=True)
    await client.call("release", **lease)
    await asyncio.sleep(0.5)
    assert not service.shutdown.is_set()
