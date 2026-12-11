"""Two workspaces on one machine, one schedules.json, real timer (#1923).

The rig: a primary and a secondary workspace joined by the in-process wire,
both pointing at the SAME config folder (one machine, one ``~/.kollab``). The
secondary runs a real HubPlugin and a real ScheduleTimer that starts with an
empty file, so it waits with no timeout. A save through the secondary's
``_schedules_save`` goes to the primary, which writes the shared file; the
primary's push then finds the file unchanged and wakes nothing. The timer must
still fire the new row.
"""

# ruff: noqa: F811
import asyncio
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from plugins.hub.schedules import RunLog, ScheduleStore, ScheduleTimer
from tests.unit.test_config_sync_service import network, no_sleep  # noqa: F401
from tests.unit.test_relay_agent_bridge import bridges  # noqa: F401


@pytest.mark.asyncio
async def test_a_row_saved_on_the_secondary_fires_in_the_secondary(
    network, monkeypatch
):
    net = network
    shared: Path = net["mac"]  # one folder for both workspaces
    monkeypatch.setattr(
        "kollabor_config.config_utils.get_config_directory", lambda: shared
    )

    right = net["right"]
    right.commands.client.state.device_name = "server-kollab"
    right.commands.client._store.save()
    secondary = right.make_config_sync(root=shared)
    secondary._sleep = no_sleep

    hub = right.plugin
    hub._identity = SimpleNamespace(is_coordinator=True)

    fired = []
    did_fire = asyncio.Event()
    first_pass = asyncio.Event()

    async def fire(row, agent, due, at):
        fired.append((row.id, agent))
        did_fire.set()
        return True, ""

    timer = ScheduleTimer(
        ScheduleStore(shared / "schedules.json"),
        RunLog(shared / "schedules-runs.jsonl"),
        fire,
        device_name="server-kollab",
    )
    real_pass = timer.pass_due

    async def counted_pass():
        delay = await real_pass()
        first_pass.set()
        return delay

    timer.pass_due = counted_pass
    hub._schedule_timer = timer
    task = asyncio.create_task(timer.run())
    try:
        # empty file: the first pass owns nothing, so the timer waits, no timeout
        await asyncio.wait_for(first_pass.wait(), timeout=10)
        assert not fired

        now = time.time()
        row = {
            "id": "ab12cd34",
            "agents": ["koordinator@server-kollab"],
            "prompt": "Hello",
            "interval_seconds": 1.0,
            "anchor": now,
            "active": True,
            "when_busy": "queue",
            "skill": "",
            "created_by": "web",
            "created_at": now,
            "updated_at": now,
            "revision": 1,
        }
        reply = await hub._schedules_save([row])
        assert reply == {"ok": True, "via": "primary"}

        # the primary's normal push comes back to the secondary
        await net["primary"].tick()
        await net["primary"].drain()
        assert (shared / "schedules.json").exists()

        try:  # a 1 s schedule must fire well inside 5 s
            await asyncio.wait_for(did_fire.wait(), timeout=5)
        except asyncio.TimeoutError:
            pytest.fail("the secondary's timer never fired the saved row")
        assert fired[0] == ("ab12cd34", "koordinator@server-kollab")
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
