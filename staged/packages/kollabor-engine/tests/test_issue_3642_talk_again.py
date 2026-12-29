"""#3642: voice turned off and at once on again is a new talk, not the one that is just ending."""

from __future__ import annotations

import asyncio

import pytest
from kollabor_engine.voice_types import JoinVoiceSessionRequest, StopVoiceSessionRequest
from test_voice_runtime_host import FakeJoinTicketSigner, FakeRuntimeBackend, _host, _request

CHAT = ("owner-1", "session-1")


async def talk_that_ends(backend, **kwargs):
    """A talk whose worker takes a moment to leave the room."""
    host = _host(backend, **kwargs)
    first = await host.create_session(*CHAT, _request())
    await host.wait_for_background_tasks()
    backend.release_stop.clear()
    stop = StopVoiceSessionRequest(generation=1, reason="user")
    ending = await host.stop_session("owner-1", first.voice_session_id, stop)
    await backend.stop_entered.wait()
    assert ending.state == "stopping"
    return host, first


@pytest.mark.asyncio
async def test_voice_on_again_while_the_last_talk_ends_starts_a_new_one():
    backend = FakeRuntimeBackend()
    host, first = await talk_that_ends(backend)

    again = await host.create_session(*CHAT, _request())
    assert again.voice_session_id != first.voice_session_id
    assert again.state == "starting"

    backend.release_stop.set()
    await host.wait_for_background_tasks()
    assert (await host.get_status("owner-1", first.voice_session_id)).state == "stopped"
    assert (await host.get_status("owner-1", again.voice_session_id)).state == "ready"
    # The end of the first one did not take the second one with it.
    same = await host.create_session(*CHAT, _request())
    assert same.voice_session_id == again.voice_session_id


@pytest.mark.asyncio
async def test_the_new_talk_can_be_joined_before_the_last_one_is_gone():
    backend = FakeRuntimeBackend()
    host, first = await talk_that_ends(
        backend, join_ticket_signer=FakeJoinTicketSigner(), livekit_url="ws://127.0.0.1:7880"
    )
    again = await host.create_session(*CHAT, _request())
    while (await host.get_status("owner-1", again.voice_session_id)).state == "starting":
        await asyncio.sleep(0)

    ticket = await host.issue_join_ticket("owner-1", again.voice_session_id, JoinVoiceSessionRequest(generation=1))

    assert again.voice_session_id in ticket.room_name
    assert (await host.get_status("owner-1", first.voice_session_id)).state == "stopping"
    backend.release_stop.set()
    await host.wait_for_background_tasks()
