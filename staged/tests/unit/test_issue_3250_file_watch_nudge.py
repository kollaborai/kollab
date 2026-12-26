"""File-watch reminders count working peers, not online peers (#3250)."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from plugins.hub.nudge_engine import NudgeEngine
from plugins.hub.plugin import HubPlugin


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("roster", "expected"),
    [
        ([{"identity": f"peer{i}", "state": "idle"} for i in range(8)], None),
        ([{"identity": "idle", "state": "idle"},
          {"identity": "busy", "state": "working"}], 1),
        ([{"identity": "peer", "state": "working"},
          {"identity": "peer", "state": "working"}], 1),
        ([], None),
        ([{"identity": "self", "state": "working"}], None),
        ([{"identity": "peer", "state": "working"}], 1),
    ],
)
async def test_file_watch_nudge_counts_only_other_working_agents(roster, expected):
    service = SimpleNamespace(inject_system_message=AsyncMock())
    bus = MagicMock()
    bus.get_service.return_value = service
    plugin = HubPlugin(event_bus=bus)
    plugin._identity = SimpleNamespace(identity="self")
    plugin._nudge_engine = NudgeEngine()
    plugin._roster = roster

    for _ in range(3):
        await plugin._parse_hub_messages({"response_text": "working", "all_tools": ["read"]})

    if expected is None:
        service.inject_system_message.assert_not_awaited()
    else:
        service.inject_system_message.assert_awaited_once_with(
            f"[nudge] {expected} other agent(s) are working. "
            "use file_watch to get notified when files change.",
            subtype="hub_nudge",
        )
