"""A secondary's schedule save wakes its own grid timer (#1923).

Two workspaces on one machine share one ``~/.kollab/schedules.json``. The
second workspace's coordinator is a secondary of the first, so a save is
forwarded to the primary, which writes the shared file. The secondary's own
timer may own a row in that file, and it waits with no timeout when it owned
nothing before, so the save has to wake it.
"""

import asyncio
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).parent.parent.parent))

from plugins.hub.plugin import HubPlugin


def _row():
    return {
        "id": "ab12cd34",
        "agents": ["lapis@other-workspace"],
        "prompt": "report the pulse",
        "interval_seconds": 60.0,
        "anchor": 1000.0,
        "active": True,
        "when_busy": "queue",
        "skill": "",
        "created_by": "web",
        "created_at": 900.0,
        "updated_at": 900.0,
        "revision": 1,
    }


class _Timer:
    def __init__(self):
        self.woken = 0

    def wake(self):
        self.woken += 1


class _Sync:
    def __init__(self, reply):
        self.reply = reply

    async def send_schedule_edit(self, rows):
        return self.reply


def _secondary(tmp_path, monkeypatch, reply):
    plugin = object.__new__(HubPlugin)
    plugin._identity = type("Identity", (), {"is_coordinator": True})()
    plugin._schedule_timer = _Timer()
    plugin._relay_agent = type("Relay", (), {"config_sync": _Sync(reply)})()
    monkeypatch.setattr(
        "kollabor_config.config_utils.get_config_directory", lambda: tmp_path
    )
    return plugin


def test_secondary_wakes_its_timer_after_the_primary_takes_the_save(tmp_path, monkeypatch):
    plugin = _secondary(tmp_path, monkeypatch, {"ok": True})
    reply = asyncio.run(plugin._schedules_save([_row()]))
    assert reply == {"ok": True, "via": "primary"}
    assert plugin._schedule_timer.woken == 1


def test_secondary_leaves_its_timer_alone_when_the_primary_refuses(tmp_path, monkeypatch):
    plugin = _secondary(tmp_path, monkeypatch, {"error": "failed"})
    reply = asyncio.run(plugin._schedules_save([_row()]))
    assert "failed" in reply["error"]
    assert plugin._schedule_timer.woken == 0
