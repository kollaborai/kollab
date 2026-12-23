"""Test Connection exercises an ACP profile through its configured adapter."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient

from kollabor_ai import LLMProfile


@pytest.mark.asyncio
async def test_acp_profile_test_uses_runner_and_reports_prompt_success(monkeypatch):
    import kollabor_engine.routes.profiles as profile_routes
    from kollabor_engine.server import create_app

    profile = LLMProfile(
        name="acp-test",
        provider="acp",
        command=("configured-acp", "--stdio"),
        cwd="/private/workspace",
        env={"HARNESS_TOKEN": "private-token"},
        model="harness-default",
        base_url="http://127.0.0.1:1/unused",
    )
    manager = SimpleNamespace(get_profile=lambda name: profile if name == profile.name else None)
    monkeypatch.setattr(profile_routes, "_get_profile_manager", lambda: manager)
    calls = {}

    class Runner:
        def __init__(self, configured, **kwargs):
            calls["profile"] = configured
            calls["kwargs"] = kwargs
            self.stderr_callback = None

        async def start(self):
            calls["started"] = True
            return "temporary-session"

        async def prompt(self, prompt):
            calls["prompt"] = prompt
            return SimpleNamespace(stop_reason="end_turn")

        async def close(self):
            calls["closed"] = True

    import kollabor.llm.acp_bridge as acp_bridge

    monkeypatch.setattr(acp_bridge, "ACPRunner", Runner)

    async with AsyncClient(
        transport=ASGITransport(app=create_app()), base_url="http://test"
    ) as client:
        response = await client.post("/profiles/acp-test/test")

    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True
    assert "prompt" in body["message"].lower()
    assert calls["started"] is True
    assert calls["prompt"]
    assert calls["closed"] is True
    assert calls["kwargs"]["remember_options"] is False
    assert calls["kwargs"]["persist_profile_resolution"] is False
    assert calls["profile"].mcp_servers == ()
    assert calls["profile"].cwd == "/private/workspace"
    assert "private-token" not in response.text
    assert "/private/workspace" not in response.text
