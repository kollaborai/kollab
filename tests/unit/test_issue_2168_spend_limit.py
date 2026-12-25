"""Spend limits persist per agent and follow the current chat's cost."""

from kollabor_agent.spend_limit import SpendLimit


def test_limit_tracks_chat_and_estimated_cost_and_survives_restart(tmp_path):
    stats = {"total_cost_usd": 0.75, "total_estimated_cost_usd": 0.25}
    limit = SpendLimit(tmp_path, "Lapis", stats, lambda: True)
    assert limit.state() == {
        "limit_usd": None, "used_usd": 1.0, "price_known": True, "paused": False
    }
    limit.set(1)
    assert limit.paused
    restored = SpendLimit(tmp_path, "Lapis", stats, lambda: True)
    assert restored.paused
    restored.set(5)
    assert not limit.paused
    stats.clear()
    assert limit.used_usd == 0
    assert limit.limit_usd == 5
    limit.set(None)
    assert not restored.paused


def test_unknown_price_only_pauses_with_limit(tmp_path):
    limit = SpendLimit(tmp_path, "Lapis", {}, lambda: False)
    assert not limit.paused
    limit.set(5)
    assert limit.paused
    assert not limit.price_known


def test_agents_share_file_without_overwriting_each_other(tmp_path):
    first = SpendLimit(tmp_path, "Lapis", {}, lambda: True)
    second = SpendLimit(tmp_path, "Opal", {}, lambda: True)
    first.set(1)
    second.set(20)
    assert first.limit_usd == 1
    assert second.limit_usd == 20
