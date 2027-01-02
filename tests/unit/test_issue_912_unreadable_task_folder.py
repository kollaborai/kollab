"""A task folder that cannot be read is not an empty task list (#912)."""

import asyncio
import os
from types import SimpleNamespace

import pytest

from plugins.hub.plugin import HubPlugin
from plugins.hub.supervisor import evaluate
from plugins.hub.task_ledger import TaskLedger
from plugins.hub.vault import AgentVault

pytestmark = pytest.mark.skipif(
    os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
    reason="file modes do not stop this user from reading",
)


@pytest.fixture
def ledger(tmp_path):
    """A ledger with one task. ``mode`` changes what its folder allows."""
    folder = tmp_path / "tasks"
    ledger = TaskLedger(tasks_dir=str(folder))
    ledger.create(assigner="koordinator", assignee="lapis", directive="resume it")
    ledger.mode = folder.chmod
    yield ledger
    folder.chmod(0o700)


def _hub(ledger):
    plugin = object.__new__(HubPlugin)
    plugin._identity = SimpleNamespace(identity="lapis")
    plugin._work_queue = None
    plugin._task_ledger = ledger
    return plugin


def _rebirth(ledger):
    vault = object.__new__(AgentVault)
    vault.identity = "lapis"
    lines = []
    vault._append_ledger_section(lines, ledger)
    return "\n".join(lines)


def test_the_task_lists_say_that_the_folder_could_not_be_read(ledger):
    ledger.mode(0)
    for text in (_hub(ledger)._tasks_list(), _hub(ledger)._tasks_mine()):
        assert "incomplete" in text
        assert "the task folder could not be read" in text
        assert str(ledger._tasks_dir) not in text


def test_hub_work_does_not_report_an_empty_list(ledger):
    ledger.mode(0)
    result = asyncio.run(_hub(ledger)._handle_hub_work_tool({"id": "work-912"}))
    assert not result.success
    assert "do not assume empty" in result.output.lower()


def test_a_restarted_agent_does_not_hear_that_it_has_no_task(ledger):
    ledger.mode(0)
    text = _rebirth(ledger)
    assert "do not assume none" in text
    assert "no card is assigned to you" not in text


def test_the_supervisor_raises_one_alert_for_the_folder(ledger):
    ledger.mode(0)
    decisions, _state = evaluate(ledger, [], now=1000)
    alerts = [d for d in decisions if d.kind == "alert_handoff_unreadable"]
    assert len(alerts) == 1
    assert alerts[0].text.startswith("could not read the task folder;")


def test_a_folder_that_only_lists_its_files_counts_them_as_unreadable(ledger):
    ledger.mode(0o400)
    errors = []
    assert ledger.get_all(read_errors=errors) == []
    assert len(errors) == 1
    assert "1 task card could not be read" in _hub(ledger)._tasks_list()


def test_a_readable_folder_without_tasks_is_still_empty(tmp_path):
    ledger = TaskLedger(tasks_dir=str(tmp_path / "tasks"))
    errors = []
    assert ledger.get_all(read_errors=errors) == []
    assert errors == []
    assert _hub(ledger)._tasks_list() == "no tasks"
    assert "no card is assigned to you" in _rebirth(ledger)


def test_a_card_that_disappears_while_the_list_is_read_is_no_error(ledger):
    errors = []
    assert ledger._load("gone", read_errors=errors) is None
    assert errors == []
