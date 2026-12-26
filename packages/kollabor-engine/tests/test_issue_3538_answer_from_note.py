"""Approval identifiers stay inside visible sealed notification text."""

from types import SimpleNamespace

import pytest
from test_issue_3534_phone_link_notes import ONE, Relay, entry, tell

pytest_plugins = ("test_issue_3534_phone_link_notes",)


@pytest.mark.asyncio
@pytest.mark.parametrize(("show_text", "text", "expected"), [
    (True, "run tests", "permission-1"),
    (False, "run tests", None),
    (True, "", None),
])
async def test_only_visible_approval_identifies_its_command(link, show_text, text, expected):
    link.records[ONE]["notify"] = entry(show_text=show_text)
    link.clients = {ONE: Relay()}
    session = SimpleNamespace(session_id="chat", _pending_permissions={("tool-1", "permission-1")})
    link._notifier.on_event(session, {
        "type": "permission_request", "tool_id": "tool-1", "permission_id": "permission-1",
        "details": {"command": text},
    })
    link.now[0] += 10
    await link._send_notes()
    [note] = link.clients[ONE].notes(ONE)
    assert note.get("approval") == expected
    if expected is None:
        assert "approval" not in note


@pytest.mark.asyncio
async def test_finished_note_has_no_approval(link):
    link.records[ONE]["notify"] = entry()
    link.clients = {ONE: Relay()}
    tell(link)
    await link._send_notes()
    assert "approval" not in link.clients[ONE].notes(ONE)[0]
