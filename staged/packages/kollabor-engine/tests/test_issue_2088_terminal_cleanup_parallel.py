"""A slow daemon must not make terminal cleanup time out once per link (#2088)."""

import asyncio
from types import SimpleNamespace

import pytest
from kollabor_engine.routes import code


@pytest.mark.asyncio
async def test_session_delete_detaches_terminal_links_concurrently(monkeypatch):
    release = asyncio.Event()
    active = 0
    peak_active = 0
    calls = 0

    class Session:
        alive = True

        def __init__(self):
            self.state = self

        async def code_call(self, op, params):
            nonlocal active, peak_active, calls
            calls += 1
            active += 1
            peak_active = max(peak_active, active)
            if calls == 2:
                release.set()
            try:
                await release.wait()
            finally:
                active -= 1
            return {"status": 200, "body": {"success": True, "data": {}}}

        def discard_terminal_history(self, link):
            pass

    session = Session()
    monkeypatch.setattr(code, "get_session_registry", lambda: {"probe": session})
    manager = code.TerminalLinkManager()
    manager.links.update({"first": ("probe", 0), "second": ("probe", 0)})
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(terminal_link_manager=manager)))

    await code.close_terminal_links_for_session(request, "probe")

    assert calls == 2
    assert peak_active == 2
