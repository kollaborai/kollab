"""ACP Test Connection failures are classified without leaking launch details."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient

from kollabor.llm.acp_bridge import ACPError
from kollabor_ai import LLMProfile


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("failure", "expected_error"),
    [
        (ACPError("ACP adapter executable not found: /private/adapter"), "adapter_not_found"),
        (ACPError("adapter did not negotiate ACP protocol version 1"), "unsupported_protocol"),
        (ACPError("login needed", error_class="authentication"), "authentication_required"),
        (TimeoutError("private timeout details"), "timeout"),
    ],
)
async def test_acp_startup_failures_are_safe_and_close_runner(
    monkeypatch, failure, expected_error
):
    import kollabor_engine.routes.profiles as profile_routes
    from kollabor_engine.server import create_app

    import kollabor.llm.acp_bridge as acp_bridge

    profile = LLMProfile(
        name="acp-failure",
        provider="acp",
        command=("configured-acp",),
        cwd="/private/workspace",
        env={"HARNESS_TOKEN": "private-token"},
        model="harness-default",
    )
    monkeypatch.setattr(
        profile_routes,
        "_get_profile_manager",
        lambda: SimpleNamespace(get_profile=lambda _name: profile),
    )
    closed = []

    class Runner:
        def __init__(self, *_args, **_kwargs):
            self.stderr_callback = None

        async def start(self):
            raise failure

        async def close(self):
            closed.append(True)

    monkeypatch.setattr(acp_bridge, "ACPRunner", Runner)

    async with AsyncClient(
        transport=ASGITransport(app=create_app()), base_url="http://test"
    ) as client:
        response = await client.post("/profiles/acp-failure/test")

    assert response.status_code == 200
    body = response.json()
    assert body["success"] is False
    assert body["error"] == expected_error
    assert "/private/" not in response.text
    assert "private-token" not in response.text
    assert "private timeout details" not in response.text
    assert closed == [True]


@pytest.mark.asyncio
async def test_acp_prompt_failure_closes_session_and_does_not_claim_success(monkeypatch):
    import kollabor_engine.routes.profiles as profile_routes
    from kollabor_engine.server import create_app

    import kollabor.llm.acp_bridge as acp_bridge

    profile = LLMProfile(
        name="acp-prompt-failure",
        provider="acp",
        command=("configured-acp",),
        model="harness-default",
    )
    monkeypatch.setattr(
        profile_routes,
        "_get_profile_manager",
        lambda: SimpleNamespace(get_profile=lambda _name: profile),
    )
    closed = []

    class Runner:
        def __init__(self, *_args, **_kwargs):
            self.stderr_callback = None

        async def start(self):
            return "temporary-session"

        async def prompt(self, _prompt):
            return SimpleNamespace(stop_reason="failed")

        async def close(self):
            closed.append(True)

    monkeypatch.setattr(acp_bridge, "ACPRunner", Runner)

    async with AsyncClient(
        transport=ASGITransport(app=create_app()), base_url="http://test"
    ) as client:
        response = await client.post("/profiles/acp-prompt-failure/test")

    assert response.status_code == 200
    body = response.json()
    assert body["success"] is False
    assert body["error"] == "prompt_failed"
    assert "session" in body["message"].lower()
    assert closed == [True]
