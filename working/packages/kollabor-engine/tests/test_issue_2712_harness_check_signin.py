"""Add Provider's ACP check must report sign-in failures (#2712)."""

from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient


@pytest.mark.asyncio
async def test_provider_check_reports_authentication_required_during_session_start(monkeypatch):
    import kollabor_engine.routes.profiles as profile_routes
    from kollabor_engine.server import create_app

    import kollabor.llm.acp_bridge as acp_bridge
    from kollabor.llm.acp_bridge import ACPError

    closed = []

    class Runner:
        def __init__(self, *_args, **_kwargs):
            self.stderr_callback = None

        async def start(self):
            raise ACPError("sign in required", error_class="authentication")

        async def close(self):
            closed.append(True)

    monkeypatch.setattr(acp_bridge, "ACPRunner", Runner)
    monkeypatch.setattr(
        profile_routes,
        "_get_profile_manager",
        lambda: SimpleNamespace(get_profile=lambda _name: None),
    )

    async with AsyncClient(
        transport=ASGITransport(app=create_app()), base_url="http://test"
    ) as client:
        response = await client.post(
            "/profiles/check",
            json={"name": "Claude Code", "provider": "acp", "command": ["claude"]},
        )

    assert response.status_code == 200, response.text
    assert response.json() == {
        "success": False,
        "error": "authentication_required",
        "message": "ACP authentication is required. Log in to the configured harness and retry.",
        "models": [],
    }
    assert closed == [True]


@pytest.mark.asyncio
async def test_provider_check_reports_authentication_required_from_harness_prompt(monkeypatch):
    import kollabor_engine.routes.profiles as profile_routes
    from kollabor_engine.server import create_app

    import kollabor.llm.acp_bridge as acp_bridge
    from kollabor.llm.acp_bridge import ACPError

    closed = []

    class Runner:
        def __init__(self, *_args, **_kwargs):
            self.stderr_callback = None

        async def start(self):
            return "temporary-session"

        async def prompt(self, _prompt):
            raise ACPError("sign in required", error_class="authentication")

        async def close(self):
            closed.append(True)

    monkeypatch.setattr(acp_bridge, "ACPRunner", Runner)
    monkeypatch.setattr(
        profile_routes,
        "_get_profile_manager",
        lambda: SimpleNamespace(get_profile=lambda _name: None),
    )

    async with AsyncClient(
        transport=ASGITransport(app=create_app()), base_url="http://test"
    ) as client:
        response = await client.post(
            "/profiles/check",
            json={"name": "Claude Code", "provider": "acp", "command": ["claude"]},
        )

    assert response.status_code == 200, response.text
    assert response.json() == {
        "success": False,
        "error": "authentication_required",
        "message": "ACP authentication is required. Log in to the configured harness and retry.",
        "models": [],
    }
    assert closed == [True]


@pytest.mark.asyncio
async def test_provider_check_returns_models_advertised_by_the_session(monkeypatch):
    import kollabor_engine.routes.profiles as profile_routes
    from kollabor_engine.server import create_app

    import kollabor.llm.acp_bridge as acp_bridge

    class Runner:
        def __init__(self, *_args, **_kwargs):
            self.stderr_callback = None

        async def start(self):
            return "temporary-session"

        async def prompt(self, _prompt):
            return SimpleNamespace(stop_reason="end_turn")

        def advertised_config_options(self):
            return [{
                "id": "model",
                "category": "model",
                "options": [{"value": "model-a"}, {"value": "model-b"}],
            }]

        async def close(self):
            return None

    monkeypatch.setattr(acp_bridge, "ACPRunner", Runner)
    monkeypatch.setattr(
        profile_routes,
        "_get_profile_manager",
        lambda: SimpleNamespace(get_profile=lambda _name: None),
    )

    async with AsyncClient(
        transport=ASGITransport(app=create_app()), base_url="http://test"
    ) as client:
        response = await client.post(
            "/profiles/check",
            json={"name": "Claude Code", "provider": "acp", "command": ["claude"]},
        )

    assert response.status_code == 200, response.text
    assert response.json() == {
        "success": True,
        "message": "ACP adapter connected.",
        "models": ["model-a", "model-b"],
    }
