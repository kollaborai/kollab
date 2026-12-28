"""Same-second Recent rows retain their shared receive order (#3074)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from plugins.hub.relay_conversations import ConversationStore
from tests.unit.test_issue_3074_recent_contact_messages import (
    PEER,
    ROOM,
    WORKSPACE,
    message,
)


def test_newer_refusal_follows_older_task_when_both_arrive_same_second(tmp_path: Path):
    store = ConversationStore(tmp_path, WORKSPACE)
    store.grant(ROOM, PEER, "sapphire")
    store.admit(
        ROOM, PEER, message(1), agent_name="sapphire", contact_name="device"
    )
    store.note_refused(ROOM, PEER, message(2), "sapphire", "device")
    with sqlite3.connect(store.path) as db:
        db.execute("UPDATE tasks SET created=1800000000 WHERE id=?", (message(1)["id"],))
        db.execute(
            "UPDATE contact_refusals SET created=1800000000 WHERE id=?",
            (message(2)["id"],),
        )

    rows = store.recent_from_contacts(ROOM, [PEER])

    assert [row["id"] for row in rows] == [message(2)["id"], message(1)["id"]]
