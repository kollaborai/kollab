"""Task outcomes reach remote recipients and report routing failures (#3323)."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.unit.test_auto_task_trigger import _make_receiver


def make_worker(tmp_path, reviewer="lead@desk"):
    hub = _make_receiver(tmp_path, identity="worker")
    hub._presence = SimpleNamespace(discover_agents_async=AsyncMock(return_value=[]))
    hub._relay_agent = SimpleNamespace(
        resolve_handle=lambda handle: handle,
        send=AsyncMock(return_value={"state": "accepted", "id": "receipt"}),
    )
    hub._trace_delivery = lambda *args, **kwargs: None
    hub._supervisor_kick = AsyncMock()
    hub._task_ledger.create(
        assigner=reviewer, assignee="worker", directive="check it", report_to=reviewer, card_id="t-1"
    )
    return hub


@pytest.mark.asyncio
async def test_remote_reviewer_receives_report_and_rework_instructions(tmp_path):
    hub = make_worker(tmp_path)
    result = await hub._handle_task_complete_tool({"task_id": "t-1", "summary": "done ✓"})
    assert result.success
    hub._relay_agent.send.assert_awaited_once()
    address, content = hub._relay_agent.send.await_args.args
    assert address == "lead@desk"
    assert "done ✓" in content
    assert "hub_msg" in content and "worker" in content
    assert "<task_reject" not in content
    assert "routed to lead@desk" in result.output


@pytest.mark.asyncio
async def test_failed_delivery_is_not_claimed(tmp_path):
    hub = make_worker(tmp_path)
    hub._relay_agent.send.return_value = {"state": "rejected", "reason": "unavailable"}
    result = await hub._handle_task_complete_tool({"task_id": "t-1", "summary": "done"})
    assert result.success
    assert "not notified" in result.output
    assert "routed to" not in result.output


@pytest.mark.asyncio
@pytest.mark.parametrize("decision", ["approve", "reject"])
async def test_remote_worker_receives_review_decision(tmp_path, decision):
    hub = _make_receiver(tmp_path, identity="lead")
    hub._presence = SimpleNamespace(discover_agents_async=AsyncMock(return_value=[]))
    hub._relay_agent = SimpleNamespace(
        resolve_handle=lambda handle: handle,
        send=AsyncMock(return_value={"state": "accepted", "id": "receipt"}),
    )
    hub._trace_delivery = lambda *args, **kwargs: None
    hub._task_ledger.create(assigner="lead", assignee="worker@desk", directive="check", report_to="lead", card_id="t-1")
    hub._task_ledger.request_qa("t-1", "done")
    handler = getattr(hub, f"_handle_task_{decision}_tool")
    result = await handler({"task_id": "t-1", "reason": "fix", "notes": "good"})
    assert result.success
    hub._relay_agent.send.assert_awaited_once()
    assert hub._relay_agent.send.await_args.args[0] == "worker@desk"
    assert "notified" not in result.output or decision == "approve"
