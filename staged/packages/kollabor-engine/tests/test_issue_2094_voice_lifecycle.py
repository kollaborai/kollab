"""Regression coverage for voice SSE and terminal-session lifecycle cleanup."""

from __future__ import annotations

import asyncio

from test_voice_livekit_runtime import client, ready_session, wait_for

pytest_plugins = ("test_voice_livekit_runtime",)


async def test_aborted_events_request_before_first_event_detaches_subscription(rig):
    opened = asyncio.Event()
    release = asyncio.Event()
    real_opened = rig.control.listener_opened

    async def pause_after_open(voice_session_id):
        await real_opened(voice_session_id)
        opened.set()
        await release.wait()

    rig.control.listener_opened = pause_after_open
    async with client(rig.app) as http:
        view = await ready_session(rig, http)
        sid = view["voice_session_id"]
        request = asyncio.create_task(http.get(f"/voice/sessions/{sid}/events"))
        await asyncio.wait_for(opened.wait(), timeout=1)
        assert rig.control.hub._subs.get(sid)

        request.cancel()
        try:
            await request
        except asyncio.CancelledError:
            pass

        assert sid not in rig.control.hub._subs
        assert rig.control.host._sessions[sid].listeners == 0
    await rig.control.shutdown()


async def test_state_transition_is_emitted_without_waiting_for_poll_interval(rig):
    rig.control._poll = 0.2
    async with client(rig.app) as http:
        view = await ready_session(rig, http)
        sid = view["voice_session_id"]
        await wait_for(
            lambda: any(
                event["event"] == "voice.state"
                and event["payload"].get("state") == "ready"
                for event in rig.control.hub._streams[sid].ring
            )
        )
        stopped = await http.request(
            "DELETE", f"/voice/sessions/{sid}", json={"generation": 1, "reason": "user"}
        )
        assert stopped.status_code == 200
        await wait_for(
            lambda: any(
                event["event"] == "voice.state"
                and event["payload"].get("state") == "stopping"
                for event in rig.control.hub._streams[sid].ring
            ),
            timeout=0.1,
        )
    await rig.control.shutdown()


async def test_terminal_session_state_and_events_are_evicted_after_grace(rig, monkeypatch):
    import kollabor_engine.voice_control as voice_control

    monkeypatch.setattr(voice_control, "TERMINAL_SESSION_TTL_S", 0.01, raising=False)
    async with client(rig.app) as http:
        view = await ready_session(rig, http)
        sid = view["voice_session_id"]
        stopped = await http.request(
            "DELETE", f"/voice/sessions/{sid}", json={"generation": 1, "reason": "user"}
        )
        assert stopped.status_code == 200
        await wait_for(
            lambda: sid not in rig.control.host._sessions
            or rig.control.host._sessions[sid].state == "stopped"
        )
        await asyncio.sleep(0.05)
        assert sid not in rig.control.host._sessions
        assert sid not in rig.control.hub._streams
        assert sid not in rig.control._disclosure
    await rig.control.shutdown()
