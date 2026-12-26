"""An agent can answer what the hub asks it, and a reviewer can send finished work back (#3320)."""

import json
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from kollabor_agent.tool_executor import ToolExecutor
from kollabor_ai.response_parser import ResponseParser
from plugins.hub.plugin import HubPlugin
from tests.unit.test_auto_task_trigger import _make_receiver

ROOT = Path(__file__).parents[2]
#: Tags the hub's own reports, task block and reminders tell an agent to write.
ASKED_FOR = (
    "task_checkpoint task_complete task_approve task_reject task_snooze"
    " lane_claim lane_release file_watch file_unwatch hub_reply"
).split()


@pytest.fixture
def executor():
    """The real tool executor, with the hub's own tag handlers registered on it."""
    tools = ToolExecutor(None, MagicMock())
    hub = object.__new__(HubPlugin)
    services = {"response_parser": ResponseParser(), "tool_executor": tools}
    hub.event_bus = SimpleNamespace(get_service=services.get)
    hub._register_pipeline_tools()
    return tools


def test_a_role_with_a_tool_list_may_write_every_tag_the_hub_asks_for(executor):
    roles = 0
    for path in ROOT.glob("bundles/agents/*/agent.json"):
        tools = json.loads(path.read_text()).get("tools") or []
        if "hub-msg" not in tools:
            continue
        roles += 1
        executor.set_bundle_scope(tools)
        assert [tag for tag in ASKED_FOR if executor._check_bundle_scope(tag)] == [], path.parent.name
        assert executor._check_bundle_scope("hub_stop"), "its list still decides everything else"
    assert roles > 10


def test_the_hub_never_asks_for_a_task_tag_nothing_reads(executor):
    text = "".join(path.read_text() for path in ROOT.glob("plugins/hub/*.py"))
    assert set(re.findall(r"<(task_[a-z]+)\b", text)) <= set(executor.plugin_handlers)


@pytest.fixture
def hubs(tmp_path):
    """The agent that gave out task t-1 and the one that did it, sharing one computer's ledger."""
    lead, worker = (_make_receiver(tmp_path, identity=name) for name in ("lead", "worker"))
    roster = [SimpleNamespace(identity=name, tags={}) for name in ("lead", "worker")]
    for hub in (lead, worker):
        hub.sent = []
        async def route(message, hub=hub):
            hub.sent.append(message)
            return []

        hub._route_message = AsyncMock(side_effect=route)
        hub._supervisor_kick = AsyncMock()
    lead._task_ledger.create(assigner="lead", assignee="worker", directive="check it", report_to="lead", card_id="t-1")
    return lead, worker, roster


async def finish(lead, worker, roster):
    """The worker reports t-1 done and the report reaches the lead. Returns what the lead reads."""
    presence = SimpleNamespace(discover_agents_async=AsyncMock(return_value=roster))
    worker._presence = presence
    done = await worker._handle_task_complete_tool({"id": "c", "task_id": "t-1", "summary": "all good"})
    assert done.success, done.error
    (report,) = worker.sent
    await lead._on_message_received(report)
    assert lead._task_ledger.get("t-1").status == "closed"
    lead._presence = presence
    return report.content


@pytest.mark.asyncio
async def test_the_report_asks_only_for_what_still_matters(hubs):
    text = await finish(*hubs)
    assert "all good" in text
    assert "<task_approve" not in text, "it was already approved when it arrived"
    assert '<task_reject id="t-1">' in text


@pytest.mark.asyncio
async def test_a_reviewer_on_a_harness_is_told_to_message_the_worker(hubs):
    lead, worker, roster = hubs
    roster[0].tags = {"provider": "acp"}  # its replies never reach the tag parser
    text = await finish(lead, worker, roster)
    assert "<task_" not in text
    assert "hub_msg" in text and "worker" in text.rsplit("all good", 1)[1]


@pytest.mark.asyncio
async def test_a_reviewer_can_send_a_finished_task_back(hubs):
    lead, worker, _ = hubs
    await finish(*hubs)
    result = await lead._handle_task_reject_tool({"id": "r", "task_id": "t-1", "reason": "no sources"})
    assert result.success, result.error
    card = lead._task_ledger.get("t-1")
    assert (card.status, card.qa_passed, card.qa_notes, card.cron_active) == ("active", False, "no sources", True)
    (back,) = lead.sent
    assert (back.to, "no sources" in back.content) == ("worker", True)


@pytest.mark.asyncio
async def test_only_the_reviewer_can_send_it_back(hubs):
    lead, worker, _ = hubs
    await finish(*hubs)
    result = await worker._handle_task_reject_tool({"id": "r", "task_id": "t-1", "reason": "let me redo it"})
    assert not result.success
    assert lead._task_ledger.get("t-1").status == "closed"


@pytest.mark.asyncio
async def test_a_reviewer_can_still_approve_and_that_is_final(hubs):
    lead, _, _ = hubs
    await finish(*hubs)
    result = await lead._handle_task_approve_tool(
        {"id": "a", "task_id": "t-1", "notes": "auto-approved on receipt"}
    )
    assert result.success, result.error
    assert lead._task_ledger.get("t-1").qa_notes == "auto-approved on receipt"
    late = await lead._handle_task_reject_tool({"id": "r", "task_id": "t-1", "reason": "changed my mind"})
    assert not late.success
    assert "already decided" in late.error, "the agent has to know that trying again is useless"
    assert lead._task_ledger.get("t-1").status == "closed"


@pytest.mark.asyncio
async def test_only_the_assigned_reviewer_can_approve_a_task(hubs):
    lead, worker, _ = hubs
    result = await worker._handle_task_approve_tool(
        {"id": "a", "task_id": "t-1", "notes": "unreviewed"}
    )
    assert not result.success
    assert lead._task_ledger.get("t-1").status == "active"
