"""Cancelling an ACP profile check waits for owned adapter cleanup."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient

from kollabor_ai import LLMProfile


@pytest.mark.asyncio
async def test_cancelled_acp_test_waits_for_runner_cleanup(monkeypatch):
    import kollabor_engine.routes.profiles as profile_routes
    from kollabor_engine.server import create_app

    import kollabor.llm.acp_bridge as acp_bridge

    prompt_started = asyncio.Event()
    close_started = asyncio.Event()
    allow_close = asyncio.Event()
    profile = LLMProfile(
        name="acp-cancel",
        provider="acp",
        command=("configured-acp",),
        model="harness-default",
    )
    monkeypatch.setattr(
        profile_routes,
        "_get_profile_manager",
        lambda: SimpleNamespace(get_profile=lambda _name: profile),
    )

    class Runner:
        def __init__(self, *_args, **_kwargs):
            self.stderr_callback = None

        async def start(self):
            return "temporary-session"

        async def prompt(self, _prompt):
            prompt_started.set()
            await asyncio.Event().wait()

        async def close(self):
            close_started.set()
            await allow_close.wait()

    monkeypatch.setattr(acp_bridge, "ACPRunner", Runner)

    async with AsyncClient(
        transport=ASGITransport(app=create_app()), base_url="http://test"
    ) as client:
        request = asyncio.create_task(client.post("/profiles/acp-cancel/test"))
        await asyncio.wait_for(prompt_started.wait(), timeout=1)
        request.cancel()
        await asyncio.wait_for(close_started.wait(), timeout=1)
        assert not request.done()
        allow_close.set()
        with pytest.raises(asyncio.CancelledError):
            await request
