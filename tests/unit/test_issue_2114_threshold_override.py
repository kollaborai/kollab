"""Session threshold override and explicit-source precedence (#2114)."""

from __future__ import annotations

from types import SimpleNamespace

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
