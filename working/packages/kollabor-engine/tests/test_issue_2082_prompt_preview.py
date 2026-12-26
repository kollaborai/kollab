"""A slow prompt preview must not block unrelated engine requests."""

import asyncio
import threading
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient
from kollabor_engine.routes import prompts
from kollabor_engine.server import create_app


@pytest.mark.asyncio
async def test_prompt_preview_keeps_health_responsive(monkeypatch):
    started, release = threading.Event(), threading.Event()
    observed = []

    def render(*args, **kwargs):
        started.set()
        observed.append(release.wait(2))
        return "rendered"

    walker = SimpleNamespace(
        base_prompt_info=lambda bundle: ("prompt", None), agent_manager=None
    )
    monkeypatch.setattr(prompts, "get_walker", lambda: walker)
    monkeypatch.setattr(prompts, "_resolve_bundle", lambda *args: object())
    monkeypatch.setattr("kollabor_ai.prompt_renderer.render_system_prompt", render)
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test") as client:
        task = asyncio.create_task(client.get("/prompts/example/preview"))
        try:
            assert await asyncio.to_thread(started.wait, 3)
            assert (await client.get("/health")).status_code == 200
        finally:
            release.set()
            response = await task
    assert response.status_code == 200, response.text
    assert observed == [True]
