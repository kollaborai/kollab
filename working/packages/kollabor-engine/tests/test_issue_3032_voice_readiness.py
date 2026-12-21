"""Voice readiness is visible before the browser requests a microphone."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from kollabor_engine.routes.voice import router
from kollabor_engine.voice_control import VoiceControl
from kollabor_engine.voice_livekit import LiveKitRuntime


@pytest.mark.asyncio
async def test_missing_server_names_the_program_and_install_command(monkeypatch):
    monkeypatch.setattr("kollabor_engine.voice_livekit.shutil.which", lambda _: None)
    runtime = LiveKitRuntime(engine_url=lambda: "", engine_token=lambda: "")
    status = await runtime.prepare()
    assert status.state == "error"
    assert "livekit-server" in status.detail
    assert "brew install livekit" in status.detail


def test_voice_readiness_reports_missing_server_and_recovers(monkeypatch):
    monkeypatch.setattr("kollabor_engine.voice_livekit.shutil.which", lambda _: None)
    runtime = LiveKitRuntime(engine_url=lambda: "", engine_token=lambda: "")
    app = FastAPI()
    app.state.voice = VoiceControl(runtime=runtime, registry=dict, platform_supported=lambda: True)
    app.include_router(router)
    with TestClient(app) as client:
        missing = client.get("/voice/readiness")
        assert missing.status_code == 200
        assert missing.json()["state"] == "error"
        assert "livekit-server" in missing.json()["detail"]
        assert "brew install livekit" in missing.json()["detail"]
        monkeypatch.setattr("kollabor_engine.voice_livekit.shutil.which", lambda _: "/bin/livekit-server")
        ready = client.get("/voice/readiness")
        assert ready.status_code == 200
        assert ready.json()["state"] == "ready"
