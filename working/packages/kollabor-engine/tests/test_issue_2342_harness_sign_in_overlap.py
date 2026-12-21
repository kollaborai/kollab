"""Overlapping harness checks keep the newest request's sign-in result (#2342)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from kollabor_ai import LLMProfile


@pytest.mark.asyncio
async def test_older_check_finishing_last_does_not_replace_newer_result(monkeypatch):
    import kollabor_engine.routes.profiles as routes

    profile = LLMProfile(
        name="overlap-2342",
        provider="acp",
        command=("agent",),
        env={},
        model="m",
    )
    monkeypatch.setattr(routes, "_HARNESS_SIGN_IN", {})
    monkeypatch.setattr(
        routes,
        "_get_profile_manager",
        lambda: SimpleNamespace(get_profile=lambda _name: profile),
    )
    entered = [asyncio.Event(), asyncio.Event()]
    release = [asyncio.Event(), asyncio.Event()]
    call_number = 0

    async def run_check(_name):
        nonlocal call_number
        index = call_number
        call_number += 1
        entered[index].set()
        await release[index].wait()
        if index == 0:
            return {"success": True}
        return {"success": False, "error": "authentication_required"}

    monkeypatch.setattr(routes, "_run_profile_test", run_check)
    older = asyncio.create_task(routes.test_profile("overlap-2342"))
    await entered[0].wait()
    newer = asyncio.create_task(routes.test_profile("overlap-2342"))
    await entered[1].wait()

    release[1].set()
    await newer
    release[0].set()
    await older

    assert routes._redacted_profile_dict(profile)["sign_in_status"] == "not_signed_in"
