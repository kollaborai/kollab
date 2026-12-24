"""Voice on a computer that cannot run it says so in plain words (#3393).

The panel is built by the daemon that owns voice: routes/panels.py calls
VoicePanel.describe in that process. A screen attached to a Mac on the network
gets that Mac's panel, so the platform check runs where voice would run.
"""

import json
import platform
import sys
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from kollabor_engine.routes import device_settings, panels
from kollabor_engine.routes import voice as voice_routes
from kollabor_engine.voice_control import VoiceControl
from kollabor_engine.voice_runtime_host import EngineRuntimeHost, RuntimeHostError
from kollabor_engine.voice_types import CreateVoiceSessionRequest, RuntimeStatus
from kollabor_voice.client import VoiceClient

from kollabor.panels import voice as voice_panel

NOT_AVAILABLE = "Not available on this computer"
NOT_AVAILABLE_DETAIL = "Voice mode needs a Mac with Apple Silicon (M1 or newer)."
SETUP_HELP = "Voice sets itself up the first time you turn it on"


class _Plugin:
    def status(self):
        return {}


class _Bus:
    def get_service(self, name):
        return _Plugin() if name == "voice_plugin" else None


class _Runtime:
    async def prepare(self):
        return RuntimeStatus(
            state="ready", component="livekit_server", detail="Voice runtime is ready."
        )


def _setup_field(sections):
    return next(f for s in sections for f in s["fields"] if f["path"] == "voice_setup")


def _on_linux(monkeypatch):
    # Patch what the checks read (sys.platform, platform.machine), never a check itself.
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(platform, "machine", lambda: "x86_64")


def _on_apple_silicon(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(platform, "machine", lambda: "arm64")


def test_panel_on_linux_says_not_available(monkeypatch):
    _on_linux(monkeypatch)
    field = _setup_field(voice_panel.voice_sections(_Plugin()))
    assert field["value"] == NOT_AVAILABLE
    assert field["help"] == NOT_AVAILABLE_DETAIL


@pytest.mark.asyncio
async def test_panel_built_by_a_linux_daemon_says_not_available(monkeypatch):
    _on_linux(monkeypatch)

    async def no_service(self, *args, **kwargs):
        raise ConnectionError("voice service is not running")

    monkeypatch.setattr(VoiceClient, "call", no_service)
    body = await voice_panel.VoicePanel().describe(
        SimpleNamespace(_event_bus=_Bus()), {}
    )
    field = _setup_field(body["sections"])
    assert field["value"] == NOT_AVAILABLE
    assert field["help"] == NOT_AVAILABLE_DETAIL


def test_panel_on_apple_silicon_keeps_setup_copy(monkeypatch):
    _on_apple_silicon(monkeypatch)
    field = _setup_field(voice_panel.voice_sections(_Plugin()))
    assert field["value"] != NOT_AVAILABLE
    assert field["help"].startswith(SETUP_HELP)


@pytest.mark.asyncio
async def test_engine_on_linux_refuses_with_the_plain_sentence(monkeypatch):
    _on_linux(monkeypatch)
    host = EngineRuntimeHost(session_resolver=None, runtime=_Runtime())
    assert (await host.prepare()).detail == NOT_AVAILABLE_DETAIL
    with pytest.raises(RuntimeHostError) as refused:
        await host.create_session("owner", "control", CreateVoiceSessionRequest())
    assert refused.value.code == "unsupported_platform"
    assert str(refused.value) == NOT_AVAILABLE_DETAIL


@pytest.mark.asyncio
async def test_engine_on_apple_silicon_hands_status_to_the_runtime(monkeypatch):
    _on_apple_silicon(monkeypatch)
    host = EngineRuntimeHost(session_resolver=None, runtime=_Runtime())
    assert (await host.prepare()).detail == "Voice runtime is ready."


@pytest.mark.asyncio
async def test_attached_computer_shows_the_voice_panel_of_the_device(monkeypatch):
    _on_linux(monkeypatch)  # the computer on screen cannot run voice itself

    async def no_service(self, *args, **kwargs):
        raise ConnectionError("voice service is not running")

    monkeypatch.setattr(VoiceClient, "call", no_service)

    class _LocalState:
        async def get_panel(self, name, params=None):
            return await voice_panel.VoicePanel().describe(
                SimpleNamespace(_event_bus=_Bus()), {}
            )

    # What the device's own daemon built, on the device's platform.
    device_panel = {
        "sections": [
            {
                "id": "setup",
                "title": "Voice Setup",
                "fields": [
                    {
                        "path": "voice_setup",
                        "value": "Installed",
                        "help": "Voice is ready on that computer.",
                    }
                ],
            }
        ]
    }

    async def live_session(session_id):
        return SimpleNamespace(device="device-1", state=_LocalState())

    async def read_on_device(session, operation, data):
        assert (operation, data) == ("read_panel", {"panel": "voice"})
        return device_panel

    monkeypatch.setattr(panels, "_live_session", live_session)
    monkeypatch.setattr(device_settings, "request_device_settings", read_on_device)
    reply = await panels.describe_panel(
        "session-1", "voice", SimpleNamespace(query_params={})
    )
    assert json.loads(reply.body) == device_panel


def test_microphone_tap_on_linux_gets_the_plain_sentence(monkeypatch):
    _on_linux(monkeypatch)

    class _Control:
        host = EngineRuntimeHost(session_resolver=None, runtime=_Runtime())
        # The real method: it hands the request to the host.
        create = VoiceControl.create

    app = FastAPI()
    app.include_router(voice_routes.router)
    app.state.voice = _Control()
    reply = TestClient(app).post("/sessions/control-1/voice", json={})
    assert reply.status_code == 422
    assert reply.json()["code"] == "unsupported_platform"
    assert reply.json()["detail"] == NOT_AVAILABLE_DETAIL
    assert reply.json()["message"] == NOT_AVAILABLE_DETAIL
