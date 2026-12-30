"""Settings > Voice records, cancels, records again and deletes a voiceprint (#3165)."""

import asyncio
import re
import time
from types import SimpleNamespace

import pytest
from kollabor_voice.client import VoiceClient

import plugins.voice_plugin as voice_module
from kollabor.panels.voice import VoicePanel
from plugins.voice_plugin import ENROLL_PASSAGE, VoicePlugin

SAVED = {"seconds": 31.0, "segments": 6, "created_at": 1.0}


class Service:
    """The device voice service as VoiceClient sees it: one microphone, one voiceprint."""

    def __init__(self, root):
        self.root, self.calls, self.owner, self.names = root, [], None, []
        self.speaker = {
            "enabled": False,
            "threshold": 0.45,
            "state": "ready",
            "detail": "",
            "voiceprint": None,
            "enrollment": None,
            "saved_at": None,
        }

    def status(self):
        return {
            "ready": True,
            "state": "listening" if self.owner else "off",
            "detail": "Transcription and speech ready",
            "owner": self.owner,
            "owner_names": self.names,
            "speech_active": True,
            "speaker": dict(self.speaker),
        }

    async def ensure(self, _update):
        return self.status()

    forget_voiceprint = VoiceClient.forget_voiceprint

    async def call(self, op, **params):
        self.calls.append(op)
        if op == "claim":
            self.owner = params["client_id"]
            return {"token": "t", "epoch": "e", "stream_id": "s", "cursor": 0}
        if op == "read":
            return {"cursor": 0, "records": []}
        if op in ("withdraw", "release"):
            self.owner = self.speaker["enrollment"] = None
        if op == "speaker_enroll":
            self.speaker["enrollment"] = {"seconds": 0.0, "target": 30.0, "dropped": 0}
        if op == "speaker_cancel":
            self.speaker["enrollment"] = None
        if op == "speaker_forget":
            forgotten = bool(self.speaker["voiceprint"])
            self.speaker["voiceprint"] = None
            return {"forgotten": forgotten, "speaker": self.speaker}
        return self.status()

    def hear(self, seconds):
        self.speaker["enrollment"]["seconds"] = seconds

    def finish(self):
        self.speaker.update(enrollment=None, voiceprint=dict(SAVED), saved_at=time.time())


@pytest.fixture
def service(tmp_path, monkeypatch):
    monkeypatch.setenv("KOLLAB_VOICE_ROOT", str(tmp_path))
    monkeypatch.setenv("KOLLAB_PROMPT_OVERRIDES_DIR", str(tmp_path / "prompts"))
    monkeypatch.setattr(voice_module, "RECORDING_TICK_S", 0.001)
    value = Service(tmp_path)
    monkeypatch.setattr("kollabor_voice.client.VoiceClient", lambda *_: value)
    monkeypatch.setattr("kollabor.panels.voice.setup_status", lambda: "Installed")
    return value


@pytest.fixture
def plugin(service):
    services = {}
    bus = SimpleNamespace(get_service=services.get, register_service=services.__setitem__)
    services["voice_plugin"] = value = VoicePlugin(event_bus=bus, config={})
    value.ctx = SimpleNamespace(_event_bus=bus)
    return value


def row_of(panel):
    [row] = [f for s in panel["sections"] for f in s["fields"] if f["path"] == "voiceprint"]
    return row


def buttons(panel):
    return {a["id"]: a["label"] for a in row_of(panel).get("actions") or []}


async def describe(plugin):
    return await VoicePanel().describe(plugin.ctx, {})


async def press(plugin, action):
    return await VoicePanel().act(plugin.ctx, action, {})


async def poll_until(plugin, done):
    """Ask as the open Settings window does, until ``done(result)``."""
    async with asyncio.timeout(10):
        while True:
            result = await press(plugin, "voiceprint_progress")
            if done(result):
                return result
            await asyncio.sleep(0)


def reading(result):
    return row_of(result["panel"]).get("body") is not None


@pytest.mark.asyncio
async def test_the_row_offers_what_can_be_done_now(plugin, service):
    panel = await describe(plugin)
    assert buttons(panel) == {"record_voiceprint": "Record Your Voice"}
    assert "Voice is off" in row_of(panel)["help"] and "poll" not in panel
    service.speaker["voiceprint"] = dict(SAVED)
    panel = await describe(plugin)
    assert buttons(panel) == {"record_voiceprint": "Record Again", "delete_voiceprint": "Delete"}
    delete = row_of(panel)["actions"][1]
    assert "cannot be undone" in delete["confirm"]  # it asks first


@pytest.mark.asyncio
async def test_record_turns_voice_on_for_the_recording_and_off_after(plugin, service):
    started = await press(plugin, "record_voiceprint")
    assert started["ok"] and started["panel"]["poll"]["action"] == "voiceprint_progress"
    result = await poll_until(plugin, reading)
    service.hear(12.0)
    row = row_of((await press(plugin, "voiceprint_progress"))["panel"])
    assert row["body"] == ENROLL_PASSAGE and row["progress"] == 0.4
    assert row["value"].startswith("Recording: 12 of 30 seconds")
    assert buttons(result["panel"]) == {"cancel_voiceprint": "Cancel"}
    service.finish()
    result = await poll_until(plugin, lambda r: r["message"])
    assert result["ok"] and result["message"].startswith("Voiceprint saved")
    assert "Only My Voice" in result["message"]  # it is off, so say how to use it
    assert "poll" not in result["panel"]
    assert not plugin.requested and service.owner is None  # the microphone is off again


@pytest.mark.asyncio
async def test_voice_that_was_on_stays_on(plugin, service):
    await plugin.start_voice()
    await press(plugin, "record_voiceprint")
    await poll_until(plugin, reading)
    service.finish()
    await poll_until(plugin, lambda r: r["message"])
    assert plugin.requested and service.owner == plugin.client_id
    await plugin.stop_voice()


@pytest.mark.asyncio
async def test_cancel_keeps_the_saved_voiceprint(plugin, service):
    service.speaker["voiceprint"] = dict(SAVED)
    await press(plugin, "record_voiceprint")
    await poll_until(plugin, reading)
    result = await press(plugin, "cancel_voiceprint")
    assert result["ok"] and result["message"] == "Recording cancelled."
    assert row_of(result["panel"])["value"] == "Saved from 31 seconds of speech"
    assert "poll" not in result["panel"] and not plugin.requested and service.owner is None


@pytest.mark.asyncio
async def test_cancel_ends_a_recording_started_with_the_command(plugin, service):
    service.owner = "another chat"
    service.speaker["enrollment"] = {"seconds": 3.0, "target": 30.0, "dropped": 0}
    panel = await describe(plugin)
    assert panel["poll"] and buttons(panel) == {"cancel_voiceprint": "Cancel"}
    await press(plugin, "cancel_voiceprint")
    assert service.speaker["enrollment"] is None and service.owner == "another chat"


@pytest.mark.asyncio
async def test_closing_settings_ends_the_recording(plugin, service, monkeypatch):
    await press(plugin, "record_voiceprint")
    await poll_until(plugin, reading)
    monkeypatch.setattr(voice_module, "RECORDING_UNWATCHED_S", -1)  # nobody asked in time
    async with asyncio.timeout(10):
        while plugin.recording:
            await asyncio.sleep(0)
    assert not plugin.requested and service.owner is None
    assert service.speaker["voiceprint"] is None


@pytest.mark.asyncio
async def test_a_conversation_that_uses_voice_is_left_alone(plugin, service):
    service.owner = "a voice call"
    result = await press(plugin, "record_voiceprint")
    assert not result["ok"] and "on in another chat" in result["message"]
    service.names = ["Kollab", "lapis"]  # a chat with an agent, not a call: say which one
    result = await press(plugin, "record_voiceprint")
    assert "the chat with Lapis" in result["message"] and "microphone" in result["message"]
    assert service.owner == "a voice call" and "claim" not in service.calls


@pytest.mark.asyncio
async def test_a_failed_recording_says_why(plugin, service):
    await press(plugin, "record_voiceprint")
    await poll_until(plugin, reading)
    service.speaker.update(enrollment=None, detail="Speaker model failed: no connection")
    result = await poll_until(plugin, lambda r: r["message"])
    assert not result["ok"] and result["message"] == "Speaker model failed: no connection"
    assert not result["errors"] and buttons(result["panel"])  # and it can be tried again
    assert not plugin.requested


@pytest.mark.asyncio
async def test_delete_removes_it(plugin, service):
    service.speaker["voiceprint"] = dict(SAVED)
    result = await press(plugin, "delete_voiceprint")
    assert result["ok"] and result["message"] == "Voiceprint deleted"
    assert row_of(result["panel"])["value"] == "None yet" and "speaker_forget" in service.calls


@pytest.mark.asyncio
async def test_no_voice_panel_text_names_a_command(plugin, service):
    def words(value):
        if isinstance(value, dict):
            for item in value.values():
                yield from words(item)
        elif isinstance(value, list):
            for item in value:
                yield from words(item)
        elif isinstance(value, str):
            yield value

    panels = [await describe(plugin)]
    service.speaker["voiceprint"] = dict(SAVED)
    panels.append(await describe(plugin))
    panels.append((await press(plugin, "record_voiceprint"))["panel"])
    panels.append((await poll_until(plugin, reading))["panel"])
    await press(plugin, "cancel_voiceprint")
    named = [text for panel in panels for text in words(panel) if re.search(r"(?<![\w.~])/voice", text)]
    assert named == []


def test_the_terminal_view_still_names_its_commands(plugin, service):
    from plugins.altview.voice_config_altview import VoiceConfigAltView

    helps = {
        w["config_path"]: w["help"]
        for section in VoiceConfigAltView(plugin)._build_sections()
        for w in section["widgets"]
    }
    assert "/voice enroll" in helps["voiceprint"] and "/voice enroll forget" in helps["voiceprint"]
    assert "/voice on" in helps["voice_setup"]


@pytest.mark.asyncio
async def test_another_computers_panel_has_no_microphone_buttons(plugin, service):
    from kollabor_engine.agent_settings_operations import _device_panel

    async def get_panel(_name):
        return await describe(plugin)

    service.speaker["voiceprint"] = dict(SAVED)
    panel = await _device_panel(
        "read_panel", {"panel": "voice"}, SimpleNamespace(get_panel=get_panel), True
    )
    assert buttons(panel) == {} and "that computer" in row_of(panel)["help"]


def test_the_passage_outlasts_the_recording():
    # Even at 220 words a minute, one reading is longer than the 30 counted seconds.
    assert len(ENROLL_PASSAGE.split()) / 220 * 60 > 30
