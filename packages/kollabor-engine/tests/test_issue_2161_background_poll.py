"""The web UI's background poll reads the cached agent list; an agent started elsewhere still appears (#2161)."""

import kollabor_engine.hub_bridge as hub_bridge  # type: ignore[import-not-found]
import kollabor_engine.routes.agents as agents_routes  # type: ignore[import-not-found]
import pytest
from httpx import ASGITransport, AsyncClient
from kollabor_engine.server import create_app  # type: ignore[import-not-found]


@pytest.mark.asyncio
async def test_an_agent_started_elsewhere_appears_after_a_background_poll(monkeypatch, tmp_path):
    clock, reads = [1000.0], []
    running = [{"agent_id": "a1", "identity": "lapis", "state": "idle", "project": str(tmp_path)}]
    bridge = hub_bridge.HubBridge()
    monkeypatch.setattr(hub_bridge.time, "time", lambda: clock[0])
    monkeypatch.setattr(bridge, "_read_presence_files", lambda: (reads.append(clock[0]), list(running))[1])
    monkeypatch.setattr(agents_routes, "_bridge", bridge)

    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test") as client:

        async def names(query=""):
            answer = await client.get(f"/agents?scope=computer{query}")
            assert answer.status_code == 200, answer.text
            return sorted(agent["agent_id"] for agent in answer.json()["live"])

        assert await names() == ["a1"]
        running.append({"agent_id": "b1", "identity": "ruby", "state": "idle", "project": str(tmp_path)})
        clock[0] += 3
        assert await names() == ["a1"]  # the next poll of a computer: nothing is read again
        assert reads == [1000.0]
        clock[0] += 3
        assert await names() == ["a1", "b1"]  # the one after it
        running.pop()
        assert await names("&refresh=true") == ["a1"]  # a person's own action sees it at once
        running.clear()
        assert await names("&refresh=true") == []
        reads.clear()
        clock[0] += 3
        assert await names() == []  # no agent is an answer, too: nothing is read again
        assert reads == []
