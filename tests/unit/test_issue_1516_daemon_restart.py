"""Restart preserves the active model and resumes after ACP startup (#1516)."""

from types import SimpleNamespace

import pytest


def test_restart_command_uses_the_profile_active_at_restart(monkeypatch):
    from kollabor import binary, daemon

    monkeypatch.setattr(binary, "kollab_argv", lambda: ["/opt/kollab"])
    argv = [
        "main.py", "--detached", "--as", "koordinator", "--agent", "koordinator",
        "--llm", "codex-cli",
    ]
    active = SimpleNamespace(name="openai_responses", model="gpt-6-luna", effort="low")

    assert daemon.restart_command(argv, active) == [
        "/opt/kollab", "--detached", "--as", "koordinator", "--agent", "koordinator",
        "--llm", "openai_responses", "--model", "gpt-6-luna", "--effort", "low",
    ]


@pytest.mark.asyncio
async def test_restart_resume_retries_until_acp_harness_is_ready():
    from kollabor import daemon
    from kollabor.state.interface import ACP_HARNESS_UNAVAILABLE

    resumed = []

    class State:
        async def resume_conversation(self, session_id):
            resumed.append(session_id)
            if len(resumed) == 1:
                raise ValueError(ACP_HARNESS_UNAVAILABLE)
            return {}

    env = {daemon.RESUME_SESSION_ENV: "saved-conversation"}
    assert await daemon.resume_after_restart(State(), env) is True
    assert resumed == ["saved-conversation", "saved-conversation"]


def test_failed_restart_resume_is_reported_to_attached_chat():
    from kollabor.daemon import publish_restart_resume_failure

    event_bus = SimpleNamespace()
    # The helper publishes through the same semantic event handled by the TUI.
    assert publish_restart_resume_failure(event_bus, "koordinator") is not None


@pytest.mark.asyncio
async def test_restart_resumes_after_profile_and_acp_startup(monkeypatch):
    from plugins.hub.plugin import HubPlugin

    plugin = HubPlugin.__new__(HubPlugin)
    plugin._identity = SimpleNamespace(identity="koordinator")
    plugin.event_bus = SimpleNamespace(get_service=lambda name: object() if name == "state_service" else None)
    calls = []
    async def resume(state_service):
        calls.append(state_service)
        return True
    monkeypatch.setattr("kollabor.daemon.resume_after_restart", resume)

    assert await plugin.resume_after_startup() is True
    assert len(calls) == 1
