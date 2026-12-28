"""A harness row shows sign-in status only from its last Check Connection (#2342)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient

from kollabor.llm.acp_bridge import ACPError
from kollabor_ai import LLMProfile


def _harness(name: str, token: str = "private-token") -> LLMProfile:
    return LLMProfile(
        name=name,
        provider="acp",
        command=("configured-acp",),
        env={"HARNESS_TOKEN": token},
        model="harness-default",
    )


def _use(monkeypatch, holder: dict) -> None:
    import kollabor_engine.routes.profiles as profile_routes

    monkeypatch.setattr(
        profile_routes,
        "_get_profile_manager",
        lambda: SimpleNamespace(
            get_profile=lambda _name: holder["profile"], is_active=lambda _name: False
        ),
    )


def _runner(monkeypatch, failure: BaseException | None) -> None:
    import kollabor.llm.acp_bridge as acp_bridge

    class Runner:
        def __init__(self, *_args, **_kwargs):
            self.stderr_callback = None

        async def start(self):
            if failure is not None:
                raise failure

        async def prompt(self, _text):
            return SimpleNamespace(stop_reason="end_turn")

        async def close(self):
            pass

    monkeypatch.setattr(acp_bridge, "ACPRunner", Runner)


async def _check_then_get(name: str) -> dict:
    from kollabor_engine.server import create_app

    async with AsyncClient(
        transport=ASGITransport(app=create_app()), base_url="http://test"
    ) as client:
        await client.post(f"/profiles/{name}/test")
        response = await client.get(f"/profiles/{name}")
    assert response.status_code == 200
    return response.json()


@pytest.mark.asyncio
async def test_passing_check_marks_the_harness_signed_in(monkeypatch):
    holder = {"profile": _harness("signed-in-2342")}
    _use(monkeypatch, holder)
    _runner(monkeypatch, None)
    body = await _check_then_get("signed-in-2342")
    assert body["sign_in_status"] == "signed_in"


@pytest.mark.asyncio
async def test_authentication_failure_marks_the_harness_not_signed_in(monkeypatch):
    holder = {"profile": _harness("not-signed-in-2342")}
    _use(monkeypatch, holder)
    _runner(monkeypatch, ACPError("login needed", error_class="authentication"))
    body = await _check_then_get("not-signed-in-2342")
    assert body["sign_in_status"] == "not_signed_in"
    assert "private-token" not in str(body)


@pytest.mark.asyncio
async def test_other_failures_and_launch_changes_drop_the_status(monkeypatch):
    holder = {"profile": _harness("changed-2342")}
    _use(monkeypatch, holder)
    _runner(monkeypatch, None)
    assert (await _check_then_get("changed-2342"))["sign_in_status"] == "signed_in"

    # A timeout says nothing about sign-in, so the old status goes.
    _runner(monkeypatch, TimeoutError("slow"))
    assert "sign_in_status" not in await _check_then_get("changed-2342")

    # A status belongs to the launch it was checked with.
    _runner(monkeypatch, None)
    await _check_then_get("changed-2342")
    holder["profile"] = _harness("changed-2342", token="another-token")
    from kollabor_engine.routes.profiles import _redacted_profile_dict

    assert "sign_in_status" not in _redacted_profile_dict(holder["profile"])


def test_unchecked_and_non_harness_profiles_have_no_status():
    from kollabor_engine.routes.profiles import _redacted_profile_dict

    assert "sign_in_status" not in _redacted_profile_dict(_harness("never-checked-2342"))
    direct = LLMProfile(name="direct-2342", provider="anthropic", model="claude-sonnet-5-5")
    assert "sign_in_status" not in _redacted_profile_dict(direct)
