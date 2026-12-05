"""Session threshold override and explicit-source precedence (#2114)."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor.state.handlers import register_state_handlers
from kollabor.state.remote import RemoteStateService
from tests.unit.test_context_compaction_runtime_status import _plugin


def test_threshold_source_precedence_and_unknown_window_fallback() -> None:
    plugin = _plugin(context_window=1_000_000, input_tokens=10_000)
    plugin._active_loadout_threshold_k = lambda: 180  # type: ignore[method-assign]
    plugin.config.values["plugins.context_compaction.token_threshold_k"] = 210

    assert plugin._resolve_threshold(1_000_000) == (180_000, "loadout")
    plugin._context_threshold_override_tokens = 150_000
    assert plugin._resolve_threshold(1_000_000) == (150_000, "session")

    plugin._context_threshold_override_tokens = None
    plugin._active_loadout_threshold_k = lambda: 0  # type: ignore[method-assign]
    assert plugin._resolve_threshold(1_000_000) == (210_000, "config")
    plugin.config.values["plugins.context_compaction.token_threshold_k"] = 0
    assert plugin._resolve_threshold(0) == (100_000, "fallback")


def test_session_override_clamps_to_window_and_survives_profile_changes() -> None:
    plugin = _plugin(context_window=200_000, input_tokens=10_000)
    plugin._context_threshold_override_tokens = 250_000
    assert plugin._resolve_threshold(200_000) == (200_000, "session")

    plugin._profile_manager = SimpleNamespace(active_profile_name="other")
    assert plugin._resolve_threshold(200_000) == (200_000, "session")
    plugin._context_threshold_override_tokens = None
    plugin.config.values["plugins.context_compaction.token_threshold_k"] = 0
    assert plugin._resolve_threshold(200_000)[1] == "automatic"


def test_loadout_clear_uses_config_source_and_snapshot_reports_winner() -> None:
    plugin = _plugin(context_window=1_000_000, input_tokens=10_000)
    plugin._active_loadout_threshold_k = lambda: 0  # type: ignore[method-assign]
    plugin.config.values["plugins.context_compaction.token_threshold_k"] = 210
    assert plugin._resolve_threshold(1_000_000) == (210_000, "config")

    plugin._context_threshold_override_tokens = 155_000
    snapshot = plugin.get_runtime_status_snapshot()
    assert snapshot["automatic_compaction_threshold_tokens"] == 155_000
    assert snapshot["threshold_source"] == "session"


@pytest.mark.asyncio
async def test_loadout_save_failure_keeps_500_classification_across_state_rpc() -> None:
    state = SimpleNamespace(
        set_context_threshold=AsyncMock(side_effect=RuntimeError("Loadout threshold save failed"))
    )
    handlers: dict[str, object] = {}
    register_state_handlers(SimpleNamespace(register=handlers.__setitem__), state)
    handler = handlers["state.set_context_threshold"]
    payload = await handler({"tokens": 150_000, "scope": "loadout"})  # type: ignore[operator]
    assert payload == {
        "error": "Loadout threshold save failed",
        "error_code": "context_threshold_save_failed",
    }

    async def call(
        _method: str, _params: dict[str, object], *, timeout: float
    ) -> object:
        return payload

    remote = RemoteStateService(SimpleNamespace(call=call))
    with pytest.raises(RuntimeError, match="Loadout threshold save failed"):
        await remote.set_context_threshold(150_000, "loadout")
