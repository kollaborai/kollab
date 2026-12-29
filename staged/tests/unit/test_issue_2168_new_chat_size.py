"""A new chat starts without the size of the chat before it (#2168)."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from kollabor_events.data_models import ConversationMessage
from plugins.context_compaction_plugin import ContextCompactionPlugin


def _plugin(session_stats, last_call):
    config = MagicMock()
    config.get = lambda key, default=None: default
    plugin = ContextCompactionPlugin("test", MagicMock(), MagicMock(), config)
    plugin._llm_service = SimpleNamespace(
        session_stats=session_stats,
        conversation_history=[ConversationMessage(role="user", content="hello again")],
        api_service=SimpleNamespace(get_last_token_usage=lambda: {"prompt_tokens": last_call}),
    )
    return plugin


def test_the_last_call_of_the_old_chat_does_not_fill_a_new_chat():
    plugin = _plugin({"input_tokens": 0, "output_tokens": 0}, last_call=420_000)
    assert plugin._get_prompt_tokens() == 0
    assert plugin._outgoing_prompt_tokens() < 100


@pytest.mark.parametrize("stats, size", [({"input_tokens": 9_000}, 9_000), ({}, 7_000), (None, 7_000)])
def test_the_chat_s_own_count_comes_first_and_the_last_call_without_one(stats, size):
    assert _plugin(stats, last_call=7_000)._get_prompt_tokens() == size
