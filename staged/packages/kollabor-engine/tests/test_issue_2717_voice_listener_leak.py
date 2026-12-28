"""App-created voice revoke listeners must not leak between engine tests."""

import pytest
from kollabor_engine.server import create_app

from kollabor_agent.voice_admission import VOICE_ADMISSION_CAPABILITIES


@pytest.fixture(scope="module")
def original_listeners():
    registry = VOICE_ADMISSION_CAPABILITIES
    with registry._lock:
        return tuple(registry._revoke_listeners)


def test_app_registers_voice_revoke_listener(original_listeners, monkeypatch):
    monkeypatch.setattr("kollabor_engine.voice_livekit._free_port", lambda *args: 12345)
    create_app()
    registry = VOICE_ADMISSION_CAPABILITIES
    with registry._lock:
        assert len(registry._revoke_listeners) == len(original_listeners) + 1
        assert tuple(registry._revoke_listeners[:-1]) == original_listeners


def test_voice_revoke_listeners_restored_after_previous_test(original_listeners):
    registry = VOICE_ADMISSION_CAPABILITIES
    with registry._lock:
        assert tuple(registry._revoke_listeners) == original_listeners
