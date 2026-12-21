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


def test_failed_restart_resume_is_reported_to_attached_chat(monkeypatch):
    from kollabor.daemon import publish_restart_resume_failure

    published = []
    monkeypatch.setattr(
        "kollabor_tui.display_tap.publish_semantic",
        lambda *args, **kwargs: published.append((args, kwargs)),
    )

    assert publish_restart_resume_failure(object(), "koordinator") is True
    assert published == [((published[0][0][0], "agent_restart_failed"), {"identity": "koordinator"})]


def test_restart_resume_failure_includes_conversation_session_id(monkeypatch):
    from kollabor import daemon

    published = []
    monkeypatch.setattr(
        "kollabor_tui.display_tap.publish_semantic",
        lambda source, event_type, **fields: published.append((event_type, fields)),
    )

    assert daemon.publish_restart_resume_failure(
        object(), "koordinator", "saved-conversation"
    ) is True
    assert published == [
        ("agent_restart_failed", {"identity": "koordinator", "session_id": "saved-conversation"})
    ]


@pytest.mark.asyncio
async def test_restart_resumes_after_profile_and_acp_startup(monkeypatch):
    from plugins.hub.plugin import HubPlugin

    plugin = HubPlugin.__new__(HubPlugin)
    plugin._identity = SimpleNamespace(identity="koordinator")
    monkeypatch.setenv("KOLLAB_RESUME_SESSION", "saved-conversation")
    state_service = object()
    llm_service = SimpleNamespace(
        conversation_logger=SimpleNamespace(session_file="saved-conversation.jsonl")
    )
    plugin.event_bus = SimpleNamespace(
        get_service=lambda name: {
            "state_service": state_service,
            "llm_service": llm_service,
        }.get(name)
    )
    published = []
    plugin._presence = SimpleNamespace(publish=lambda: published.append(True))
    calls = []
    async def resume(state_service):
        calls.append(state_service)
        return True
    monkeypatch.setattr("kollabor.daemon.resume_after_restart", resume)

    assert await plugin.resume_after_startup() is True
    assert calls == [state_service]
    assert plugin._identity.session_log == "saved-conversation.jsonl"
    assert published == [True]


@pytest.mark.asyncio
async def test_restart_without_state_service_reports_failure_to_attached_chat(monkeypatch):
    from plugins.hub.plugin import HubPlugin

    monkeypatch.setenv("KOLLAB_RESUME_SESSION", "saved-conversation")
    events = []
    monkeypatch.setattr(
        "kollabor.daemon.publish_restart_resume_failure",
        lambda *args: events.append(args),
    )
    plugin = HubPlugin.__new__(HubPlugin)
    plugin._identity = SimpleNamespace(identity="koordinator")
    plugin.event_bus = SimpleNamespace(get_service=lambda name: None)

    assert await plugin.resume_after_startup() is False
    assert events == [(plugin.event_bus, "koordinator", "saved-conversation")]


@pytest.mark.asyncio
async def test_restart_without_state_service_drops_the_resume_request(monkeypatch):
    import os

    from plugins.hub.plugin import HubPlugin

    monkeypatch.setenv("KOLLAB_RESUME_SESSION", "saved-conversation")
    monkeypatch.setattr("kollabor.daemon.publish_restart_resume_failure", lambda *args: True)
    plugin = HubPlugin.__new__(HubPlugin)
    plugin._identity = SimpleNamespace(identity="koordinator")
    plugin.event_bus = SimpleNamespace(get_service=lambda name: None)

    assert await plugin.resume_after_startup() is False
    assert "KOLLAB_RESUME_SESSION" not in os.environ  # read once at boot, then dropped
