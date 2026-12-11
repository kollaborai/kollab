"""Terminal voice sessions retain replay briefly and then stay bounded."""

from __future__ import annotations

from test_voice_livekit_runtime import client, ready_session, wait_for

pytest_plugins = ("test_voice_livekit_runtime",)


async def test_terminal_state_remains_available_during_replay_grace(rig):
    async with client(rig.app) as http:
        view = await ready_session(rig, http)
        sid = view["voice_session_id"]
        stopped = await http.request(
            "DELETE", f"/voice/sessions/{sid}", json={"generation": 1, "reason": "user"}
        )
        assert stopped.status_code == 200
        await wait_for(lambda: rig.control.host._sessions[sid].state == "stopped")

        stream = await rig.control.subscribe(sid, None)
        terminal = await anext(stream)
        assert terminal["event"] == "voice.state"
        assert terminal["payload"]["state"] == "stopped"
        await stream.aclose()
    await rig.control.shutdown()


async def test_terminal_host_rings_and_disclosures_obey_the_session_cap(rig, monkeypatch):
    import kollabor_engine.voice_control as voice_control

    monkeypatch.setattr(voice_control, "MAX_TERMINAL_SESSIONS", 2)
    async with client(rig.app) as http:
        session_ids = []
        for _ in range(3):
            view = await ready_session(rig, http)
            sid = view["voice_session_id"]
            session_ids.append(sid)
            stopped = await http.request(
                "DELETE",
                f"/voice/sessions/{sid}",
                json={"generation": 1, "reason": "user"},
            )
            assert stopped.status_code == 200
            await wait_for(lambda: rig.control.host._sessions[sid].state == "stopped")

        await wait_for(lambda: len(rig.control.host._sessions) <= 2)
        assert len(rig.control.hub._streams) <= 2
        assert len(rig.control._disclosure) <= 2
        assert session_ids[-1] in rig.control.host._sessions
    await rig.control.shutdown()
