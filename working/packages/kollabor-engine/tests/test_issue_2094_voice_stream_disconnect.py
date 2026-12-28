"""A disconnected voice events client releases its live queue."""

from __future__ import annotations

from kollabor_engine.routes import voice as voice_routes
from starlette.requests import Request
from test_voice_livekit_runtime import client, ready_session

pytest_plugins = ("test_voice_livekit_runtime",)


async def test_midstream_disconnect_detaches_events_queue(rig):
    async with client(rig.app) as http:
        view = await ready_session(rig, http)
        sid = view["voice_session_id"]
        path = f"/voice/sessions/{sid}/events"
        request = Request(
            {
                "type": "http",
                "asgi": {"version": "3.0"},
                "http_version": "1.1",
                "method": "GET",
                "scheme": "http",
                "path": path,
                "raw_path": path.encode(),
                "query_string": b"",
                "headers": [],
                "client": ("test", 1),
                "server": ("test", 80),
                "root_path": "",
                "app": rig.app,
            }
        )
        response = await voice_routes.voice_session_events(request, sid, None)
        assert hasattr(response, "body_iterator"), response.body
        first = await anext(response.body_iterator)
        assert "voice.state" in first["data"]
        assert rig.control.hub._subs.get(sid)
        await response.body_iterator.aclose()

        assert sid not in rig.control.hub._subs
        assert rig.control.host._sessions[sid].listeners == 0
    await rig.control.shutdown()
