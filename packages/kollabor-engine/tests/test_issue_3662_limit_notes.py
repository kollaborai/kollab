"""When a paired phone hears that an agent nears or reaches its spend limit (#3662), through a real session's events."""

import pytest
from test_issue_3534_phone_link_notes import ONE, Relay, entry
from test_issue_3534_phone_notify import FINISHED, on_phone

pytest_plugins = ("test_issue_3534_phone_notify", "test_issue_3534_phone_link_notes")


async def spent(chat, used, limit=5, price_known=True):
    """The agent says how much of its limit it used, as it does after each call to its model."""
    paused = limit is not None and (not price_known or used >= limit)
    await chat.event(
        "spend_limit",
        state={
            "limit_usd": limit,
            "used_usd": used,
            "price_known": price_known,
            "paused": paused,
        },
    )


NEAR = ("chat", "near_limit", "$4.00 of $5")
PAUSED = ("chat", "at_limit", "$5")


@pytest.mark.asyncio
async def test_eighty_percent_is_told_once_and_the_pause_after_it(world):
    chat = world.chat()
    await spent(chat, 3.95)
    world.later(60)
    assert chat.due() == []
    await spent(chat, 4.0)
    world.later(9)
    assert chat.due() == []  # it waits as an approval does
    world.later(1)
    assert chat.due() == [NEAR]
    await spent(chat, 4.6)
    world.later(60)
    assert chat.due() == []
    await spent(chat, 5.02)
    world.later(10)
    assert chat.due() == [PAUSED]
    await spent(chat, 5.02)
    world.later(60)
    assert chat.due() == []


@pytest.mark.asyncio
async def test_a_raised_limit_and_a_new_chat_end_the_wait(world):
    chat = world.chat()
    await spent(chat, 5.0)
    await spent(chat, 5.0, limit=6)  # 83 % of the new one: its owner was just here
    world.later(60)
    assert chat.due() == []
    await spent(chat, 6.1, limit=6)
    await spent(chat, 0.0, limit=6)  # New Chat
    world.later(60)
    assert chat.due() == []
    await spent(chat, 4.9, limit=6)
    world.later(10)
    assert chat.due() == [("chat", "near_limit", "$4.90 of $6")]


@pytest.mark.asyncio
async def test_no_limit_says_nothing_and_no_price_says_why(world):
    chat = world.chat()
    await spent(chat, 900.0, limit=None)
    world.later(60)
    assert chat.due() == []
    await spent(chat, 0.0, price_known=False)
    world.later(10)
    assert chat.due() == [("chat", "no_price", "")]


@pytest.mark.asyncio
async def test_a_turn_that_the_limit_cut_is_paused_and_not_finished(world):
    chat = world.chat()
    with on_phone():
        await chat.send("one")
        await chat.send("two")
    await chat.finish("one")
    assert chat.due() == [FINISHED]
    world.later(60)
    await spent(chat, 5.1)
    await chat.finish("two", stop_reason="spend_limit")
    world.later(10)
    assert chat.due() == [PAUSED]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("state", "show_text", "body"),
    [
        ({"used_usd": 4.1}, True, "Near its spend limit: $4.10 of $5"),
        ({"used_usd": 4.1}, False, "Near its spend limit"),
        ({"used_usd": 5.0, "paused": True}, True, "Paused at its spend limit: $5"),
        (
            {"price_known": False, "paused": True},
            True,
            "Paused: no known price for this model",
        ),
    ],
)
async def test_every_phone_with_notifications_on_gets_it(link, state, show_text, body):
    link.records[ONE]["notify"] = entry(
        finished=False, approval=False, show_text=show_text
    )
    link.clients = {ONE: Relay()}
    session = type("Session", (), {"session_id": "chat", "spend_limit": None})()
    state = {
        "limit_usd": 5,
        "used_usd": 0.0,
        "price_known": True,
        "paused": False,
        **state,
    }
    link._notifier.on_event(session, {"type": "spend_limit", "state": state})
    session.spend_limit = state
    link.now[0] += 10
    await link._send_notes()
    [note] = link.clients[ONE].notes(ONE)
    assert note["body"] == body
