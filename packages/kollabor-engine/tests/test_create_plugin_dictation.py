"""Words for a text field: the page sends one recording, and the voice service writes it down."""

import base64

import pytest
from kollabor_engine import phone_link, voice_here, voice_page
from kollabor_engine.voice_computers import FarVoice
from kollabor_engine.voice_here import HereVoice
from kollabor_engine.voice_runtime_host import RuntimeHostError
from kollabor_voice import adpcm
from test_issue_3638_voice_page import computer, page, web  # noqa: F401 - fixtures

SECOND = b"\0\1" * 16000


@pytest.fixture
def loads(monkeypatch):
    """What the speech model says each time it is asked if it is loaded."""
    answers = []

    async def load(_self):
        answer = answers.pop(0) if answers else True
        if isinstance(answer, Exception):
            raise answer
        return {"on": answer}

    monkeypatch.setattr(HereVoice, "load", load)
    monkeypatch.setattr(voice_page, "LOAD_AGAIN_S", 0)
    return answers


async def test_a_recording_goes_in_parts_and_the_last_brings_the_words(web, computer, loads):  # noqa: F811
    loads += [False, False]
    computer.speaker = {"text": "List all of my chapters."}
    said = await web.post("/voice/dictation", content=SECOND * 5)
    assert (said.status_code, said.json()) == (200, {"text": "List all of my chapters."})
    asked = [request for op, request in computer.calls]
    assert [request["last"] for request in asked] == [False, False, True]
    assert len({request["id"] for request in asked}) == 1
    assert b"".join(base64.b64decode(request["sound"]) for request in asked) == SECOND * 5
    assert computer.stopped == 0, "a talk goes on"


async def test_the_model_loads_while_the_person_talks(web, computer, loads):  # noqa: F811
    loads += [False]
    computer.speaker = {"text": ""}
    said = await web.post("/voice/dictation")
    assert (said.status_code, said.json(), loads) == (200, {"text": ""}, [])
    # The voice service hears of it, so that it ends by itself when nothing more comes.
    assert [(op, request["sound"], request["last"]) for op, request in computer.calls] == [("dictate", "", True)]
    loads += [RuntimeHostError("voice_missing", 409, "Voice is not set up on Desk yet.")]
    assert (await web.post("/voice/dictation")).status_code == 409, "before they talked for a minute"


@pytest.mark.parametrize(
    ("sound", "answer", "status", "says"),
    [
        (b"odd", True, 400, "sound"),
        (SECOND * 66, True, 413, "too large"),
        (SECOND, RuntimeHostError("voice_missing", 409, "Voice is not set up on Desk yet."), 409, "not set up"),
        (SECOND, RuntimeError("The model did not load."), 503, "did not load"),
        (SECOND, True, 503, "."),  # the voice service does not answer
    ],
)
async def test_what_goes_wrong_is_said_in_words(web, computer, loads, sound, answer, status, says):  # noqa: F811
    loads.append(answer)
    said = await web.post("/voice/dictation", content=sound)
    assert said.status_code == status and says in said.text


async def test_voice_on_another_computer_writes_it_down_too(monkeypatch):
    """The sound goes there packed, as the rest of a talk does."""
    asked = []

    async def ask_device(_socket, _handle, _operation, question):
        asked.append(question)
        return {"text": "Hello."}

    monkeypatch.setattr("kollabor_engine.voice_computers.ask_device", ask_device)
    far = FarVoice("1", "Desk")
    far.routes = [("socket", "agent@desk")]
    assert await far.ask("dictate", sound=SECOND, id="a", last=True) == {"text": "Hello."}
    sent = asked[0]["with"]
    assert (sent["id"], sent["last"]) == ("a", True) and len(sent["sound"]) < len(SECOND) / 2

    class There:
        async def ask(self, what, **data):
            return {"text": f"{what} {data['id']} {len(data['sound'])}"}

    monkeypatch.setattr(voice_here, "_here", There())
    said = await voice_here.answer(asked[0], writable=False)
    assert said == {"text": f"dictate a {len(adpcm.unpack(base64.b64decode(sent['sound'])))}"}


def test_a_paired_phone_may_dictate():
    assert phone_link.voice_route_allowed("POST", "/voice/dictation")
    assert not phone_link.voice_route_allowed("GET", "/voice/dictation")
