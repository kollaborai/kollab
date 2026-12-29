"""Room posts tolerate a notifier left by an earlier test."""

from unittest.mock import MagicMock

import pytest
from kollabor_engine.session import EngineSession

from unit.test_issue_3326_tool_only_reply import (
    test_a_room_post_is_shared_when_the_turn_ends_on_its_tool_call as room_post,
)


@pytest.mark.asyncio
@pytest.mark.parametrize(("clean", "shared"), [("", True), ("A private answer", False)])
async def test_room_post_with_leftover_phone_notifier(monkeypatch, clean, shared):
    notifier = MagicMock()
    monkeypatch.setattr(EngineSession, "phone_notifier", notifier)
    await room_post(monkeypatch, clean, shared)
    notifier.person_acted.assert_not_called()
