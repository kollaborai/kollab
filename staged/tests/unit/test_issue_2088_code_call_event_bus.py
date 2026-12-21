"""The terminal bridge must tolerate an absent optional event bus (#2088)."""

import asyncio

from kollabor import code_service
from kollabor.state.local import LocalStateService


def test_code_call_without_event_bus_reaches_code_service(monkeypatch):
    service = LocalStateService.__new__(LocalStateService)
    service._llm_service = None
    expected = {"status": 200, "body": {"success": True, "data": {}}}

    async def fake_call(op, params, *, settings):
        return expected

    monkeypatch.setattr(code_service, "call", fake_call)

    assert asyncio.run(service.code_call("fs.tree", {})) == expected
