"""Keep terminal choices inside the existing loadout activation contract (#908)."""

import asyncio
import inspect
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from kollabor.llm.llm_coordinator import LLMService
from plugins.altview.loadout_altview import LoadoutListAltView
from tests.unit.test_issue_594_attach_resolve_before_close import (
    _FakeProfileManager,
    _profile,
    _state,
)


def _picker(provider="openai", effort="high", *, attached=False):
    profile = SimpleNamespace(
        name="shared", provider=provider, model="old", effort="low", revision=1,
        get_provider=lambda: provider, get_model=lambda: "old", get_effort=lambda: "low",
    )
    choice = SimpleNamespace(
        name="new-high", provider_profile="shared", provider=provider,
        model="new", effort=effort, implicit=True, session_only=True,
    )
    profiles = SimpleNamespace(
        get_profile=Mock(return_value=profile), get_active_profile=Mock(return_value=profile),
    )
    manager = SimpleNamespace(
        activate=AsyncMock(), list_loadouts=lambda: [], provider_profiles=lambda: [],
        list_choices=lambda _options: [
            {"profile": "shared", "provider": provider, "model": "new", "effort": effort}
        ],
    )
    api = SimpleNamespace(_profile=profile, model="old")

    async def switch(_name, *, persist, session_profile=None):
        api._profile = session_profile or profile
        api.model = api._profile.model
        return True

    llm = SimpleNamespace(api_service=api, switch_profile=AsyncMock(side_effect=switch))
    harness = SimpleNamespace(
        advertised_config_options=Mock(return_value=[
            {"id": "model", "category": "model", "currentValue": "old",
             "options": [{"value": "new"}, {"value": "old"}]},
            {"id": "effort", "category": "thought_level", "currentValue": "low",
             "options": [{"value": "low"}]},
        ]),
        set_config_option=AsyncMock(),
    )
    state = SimpleNamespace(
        _rpc=object() if attached else None,
        set_active_profile=AsyncMock(return_value=SimpleNamespace(
            name="shared", model="new", effort=effort,
        )),
    )
    services = {"llm_service": llm, "acp_orchestrator": harness, "state_service": state}
    bus = SimpleNamespace(get_service=Mock(side_effect=services.get))
    view = LoadoutListAltView()
    view.set_context(manager=manager, profile_manager=profiles, event_bus=bus)
    return view, choice, profile, llm, harness, state, bus


def _assert_refused(view):
    assert view.result_activated is False
    assert view.result_loadout is None
    assert "session-only choices are unavailable" in view._activate_error.lower()
    assert view._activating is False


@pytest.mark.asyncio
@pytest.mark.parametrize("attached", [False, True])
async def test_native_session_rows_cannot_change_shared_profile_or_other_session(attached):
    view, choice, profile, llm, _harness, state, bus = _picker(attached=attached)
    other_session = SimpleNamespace(profile=profile)

    await view._run_activate(choice)

    _assert_refused(view)
    assert (other_session.profile.model, other_session.profile.effort) == ("old", "low")
    assert llm.api_service._profile is profile
    llm.switch_profile.assert_not_awaited()
    state.set_active_profile.assert_not_awaited()
    view._manager.activate.assert_not_awaited()
    bus.get_service.assert_not_called()


@pytest.mark.asyncio
async def test_session_rows_never_wait_with_a_profile_snapshot_during_an_edit():
    view, choice, profile, llm, *_rest = _picker()
    entered, release = asyncio.Event(), asyncio.Event()

    @asynccontextmanager
    async def transition():
        entered.set()
        await release.wait()
        yield

    llm.provider_transition = transition
    activation = asyncio.create_task(view._run_activate(choice))
    waiting = asyncio.create_task(entered.wait())
    try:
        await asyncio.wait({activation, waiting}, return_when=asyncio.FIRST_COMPLETED)
        profile.revision += 1
        release.set()
        await activation
        _assert_refused(view)
        assert not entered.is_set()
        llm.switch_profile.assert_not_awaited()
    finally:
        release.set()
        waiting.cancel()
        await asyncio.gather(activation, waiting, return_exceptions=True)


@pytest.mark.asyncio
async def test_stale_acp_effort_row_cannot_touch_harness_or_apply_half_a_choice():
    view, choice, _profile_obj, llm, harness, _state_obj, bus = _picker("acp", "stale")

    await view._run_activate(choice)

    _assert_refused(view)
    harness.advertised_config_options.assert_not_called()
    harness.set_config_option.assert_not_awaited()
    llm.switch_profile.assert_not_awaited()
    bus.get_service.assert_not_called()


@pytest.mark.asyncio
async def test_attached_acp_row_is_refused_before_profile_switch_rpc():
    view, choice, _profile_obj, _llm, _harness, state, bus = _picker("acp", attached=True)

    await view._run_activate(choice)

    _assert_refused(view)
    state.set_active_profile.assert_not_awaited()
    bus.get_service.assert_not_called()


def test_picker_offers_only_existing_loadout_rows():
    view, *_rest = _picker()

    assert view._build_sections() == [("Loadouts", [])]


def test_profile_switch_cannot_accept_a_caller_owned_profile_snapshot():
    assert "session_profile" not in inspect.signature(LLMService.switch_profile).parameters


@pytest.mark.asyncio
async def test_attached_state_keeps_its_existing_acp_model_override_boundary():
    profile = _profile("harness", "acp")
    profiles = _FakeProfileManager([profile], "harness")
    harness = SimpleNamespace(active=True, _loadout_override=None)
    harness.advertised_config_options = Mock(return_value=[
        {"id": "model", "category": "model", "currentValue": "old",
         "options": [{"value": "new"}, {"value": "old"}]},
    ])
    harness.set_config_option = AsyncMock(return_value=[
        {"id": "model", "category": "model", "currentValue": "new"},
    ])

    with pytest.raises(ValueError, match="ACP profile owns model settings"):
        await _state(profiles, harness).set_active_profile("harness", model="new", persist=False)

    harness.set_config_option.assert_not_awaited()
    assert profiles.set_calls == []
    assert profiles.update_calls == []


@pytest.mark.asyncio
async def test_saved_loadout_activation_still_uses_the_loadout_owner_and_reports_errors():
    view, choice, *_rest = _picker()
    choice.session_only = False
    view._manager.activate.return_value = choice

    await view._run_activate(choice)

    assert view.result_loadout is choice
    assert view.result_activated is True
    view._manager.activate.assert_awaited_once_with(choice, view._event_bus)

    view.result_loadout = None
    view.result_activated = False
    view._manager.activate.side_effect = ValueError("harness refused selected model")
    await view._run_activate(choice)

    assert view.result_activated is False
    assert "harness refused selected model" in view._activate_error
