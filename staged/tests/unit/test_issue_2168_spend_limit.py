"""Spend limits persist per agent and follow the current chat's cost."""

from kollabor_agent.spend_limit import SpendLimit


def test_limit_tracks_chat_and_estimated_cost_and_survives_restart(tmp_path):
    stats = {"total_cost_usd": 0.75, "total_estimated_cost_usd": 0.25}
    limit = SpendLimit(tmp_path, lambda: "Lapis", stats, lambda: True)
    assert limit.state() == {
        "limit_usd": None, "used_usd": 1.0, "price_known": True, "paused": False
    }
    limit.set(1)
    assert limit.paused
    restored = SpendLimit(tmp_path, lambda: "Lapis", stats, lambda: True)
    assert restored.paused
    restored.set(5)
    assert not limit.paused
    stats.clear()
    assert limit.used_usd == 0
    assert limit.limit_usd == 5
    limit.set(None)
    assert not restored.paused


def test_unknown_price_only_pauses_with_limit(tmp_path):
    limit = SpendLimit(tmp_path, lambda: "Lapis", {}, lambda: False)
    assert not limit.paused
    limit.set(5)
    assert limit.paused
    assert not limit.price_known


def test_agents_share_file_without_overwriting_each_other(tmp_path):
    first = SpendLimit(tmp_path, lambda: "Lapis", {}, lambda: True)
    second = SpendLimit(tmp_path, lambda: "Opal", {}, lambda: True)
    first.set(1)
    second.set(20)
    assert first.limit_usd == 1
    assert second.limit_usd == 20


def test_conversation_snapshot_restores_both_costs():
    from kollabor_ai.conversation_manager import ConversationManager

    manager = ConversationManager.__new__(ConversationManager)
    manager._session_stats = {
        "total_cost_usd": 1.25,
        "total_estimated_cost_usd": 0.75,
        "cut_by_spend_limit": 1,
    }
    snapshot = manager._session_stats_snapshot()
    manager._session_stats.clear()
    manager._restore_session_stats(snapshot)
    assert manager._session_stats["total_cost_usd"] == 1.25
    assert manager._session_stats["total_estimated_cost_usd"] == 0.75
    assert manager._session_stats["cut_by_spend_limit"] == 1


def test_conversation_snapshot_discards_invalid_costs():
    from kollabor_ai.conversation_manager import ConversationManager

    manager = ConversationManager.__new__(ConversationManager)
    manager._session_stats = {}
    manager._restore_session_stats({
        "total_cost_usd": float("nan"),
        "total_estimated_cost_usd": -1,
    })
    assert not {"total_cost_usd", "total_estimated_cost_usd"} & manager._session_stats.keys()


def test_a_new_chat_empties_every_counter_in_its_own_form():
    from kollabor_ai.conversation_manager import ConversationManager

    manager = ConversationManager.__new__(ConversationManager)
    manager._session_stats = {
        "messages": 4, "total_cost_usd": 1.25, "input_tokens_estimated": True,
        "last_cost_model": "gpt-5.4", "acp_usage": {"used": 9},
    }
    manager.reset_session("new-chat")
    # repr: 0, 0.0 and False are equal to each other
    assert repr(manager._session_stats) == repr({
        "messages": 0, "total_cost_usd": 0.0, "input_tokens_estimated": False,
        "last_cost_model": "", "acp_usage": {},
    })
