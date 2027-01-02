"""Same-second Recent rows retain their shared receive order (#3074)."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

from plugins.hub.relay_conversations import ConversationStore
from tests.unit.test_issue_3074_recent_contact_messages import (
    PEER,
    ROOM,
    WORKSPACE,
    message,
)


def same_second(db: sqlite3.Connection) -> None:
    now = int(time.time())
    db.execute("UPDATE tasks SET created=?", (now,))
    db.execute("UPDATE contact_refusals SET created=?", (now,))


def test_newer_refusal_follows_older_task_when_both_arrive_same_second(tmp_path: Path):
    store = ConversationStore(tmp_path, WORKSPACE)
    store.grant(ROOM, PEER, "sapphire")
    store.admit(ROOM, PEER, message(1), agent_name="sapphire", contact_name="device")
    store.note_refused(ROOM, PEER, message(2), "sapphire", "device")
    with sqlite3.connect(store.path) as db:
        same_second(db)

    rows = store.recent_from_contacts(ROOM, [PEER])

    assert [row["id"] for row in rows] == [message(2)["id"], message(1)["id"]]


def test_a_message_without_a_contact_entry_is_older_than_one_with_it(tmp_path: Path):
    """A message sent before the device became a contact, or pushed out by the 20 newest, has no entry to compare."""
    store = ConversationStore(tmp_path, WORKSPACE)
    store.grant(ROOM, PEER, "sapphire")
    for number in (1, 2, 3):
        store.admit(ROOM, PEER, message(number), agent_name="sapphire")
    store.admit(ROOM, PEER, message(4), agent_name="sapphire", contact_name="device")
    store.note_refused(ROOM, PEER, message(5), "sapphire", "device")
    with sqlite3.connect(store.path) as db:
        same_second(db)

    rows = store.recent_from_contacts(ROOM, [PEER])

    assert [row["id"] for row in rows] == [message(n)["id"] for n in (5, 4, 3, 2, 1)]
