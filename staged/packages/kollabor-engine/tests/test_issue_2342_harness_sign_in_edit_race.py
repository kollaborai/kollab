"""A connection result is tied to the harness configuration it tested (#2342)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from kollabor_ai import LLMProfile


@pytest.mark.asyncio
async def test_edit_during_check_does_not_certify_the_new_launch(monkeypatch):
    import kollabor_engine.routes.profiles as routes

    holder = {
        "profile": LLMProfile(
            name="race-2342",
            provider="acp",
            command=("agent",),
            env={"TOKEN": "old"},
            model="m",
        )
    }
    monkeypatch.setattr(
        routes,
        "_get_profile_manager",
        lambda: SimpleNamespace(get_profile=lambda _name: holder["profile"]),
    )
    monkeypatch.setattr(routes, "_HARNESS_SIGN_IN", {})
    started, release = asyncio.Event(), asyncio.Event()

    async def delayed_check(_name):
        started.set()
        await release.wait()
        return {"success": True, "profile": "race-2342"}

    monkeypatch.setattr(routes, "_run_profile_test", delayed_check)
    checking = asyncio.create_task(routes.test_profile("race-2342"))
    await started.wait()
    holder["profile"] = LLMProfile(
        name="race-2342",
        provider="acp",
        command=("agent",),
        env={"TOKEN": "new"},
        model="m",
    )
    release.set()
    await checking

    assert "sign_in_status" not in routes._redacted_profile_dict(holder["profile"])
