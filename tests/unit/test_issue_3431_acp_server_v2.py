"""Issue #3431: the inbound ACP server speaks protocol v2 to editors."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from acp._transport import memory_transport_pair
from acp.exceptions import RequestError
from acp.experimental import v2 as acp_v2
from acp.experimental.negotiation import AgentProtocolRouter

from kollabor import acp_server
from kollabor.acp_server import KollabACPAgent


class FakeEditor:
    def __init__(self):
        self.updates = []

    async def session_update(self, session_id, update, **kwargs):
        self.updates.append((session_id, update))

    async def request_permission(self, **kwargs):
        raise AssertionError("permission requests are outside issue #3431 slice A")


@pytest.fixture
def engine_factory(monkeypatch):
    import kollabor_engine.session as module

    class Engine:
        instances = []

        def __init__(self, session_id, **kwargs):
            self.session_id = session_id
            self.workspace = kwargs.get("workspace")
            self.approval_mode = kwargs.get("approval_mode", "confirm_all")
            self.daemon = SimpleNamespace(rpc=SimpleNamespace(call=AsyncMock(return_value={})))
            self.state = SimpleNamespace(
                get_conversation=AsyncMock(
                    return_value=SimpleNamespace(session_id=f"native-{session_id}")
                )
            )
            self.initialize = AsyncMock()
            self.shutdown = AsyncMock()
            self.events = asyncio.Queue()
            self.subscribe = lambda: self.events
            self.unsubscribe = lambda events: None
            self.instances.append(self)

    monkeypatch.setattr(module, "EngineSession", Engine)
    return Engine


def _router(agent):
    router = acp_server._create_protocol_router(agent)
    assert isinstance(router, AgentProtocolRouter)
    return router


def _editor_pair(router):
    editor_transport, agent_transport = memory_transport_pair()
    server = router.connect(agent_transport)
    editor = FakeEditor()
    client = acp_v2.ClientSideConnection(editor, editor_transport)
    return editor, client, server


def _initialize_params(version):
    return {
        "protocolVersion": version,
        "info": {"name": "fake-editor", "version": "1"},
        "capabilities": {},
    }


@pytest.mark.asyncio
async def test_server_uses_v2_router_and_refuses_v1(engine_factory, monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    agent = KollabACPAgent()
    editor, client, server = _editor_pair(_router(agent))
    try:
        with pytest.raises(RequestError) as failure:
            await client._conn.send_request("initialize", _initialize_params(1))
        assert "Unsupported ACP protocol 1" in failure.value.data["details"]
        assert editor.updates == []
    finally:
        await client.close()
        await server.close()
        await agent.shutdown()


@pytest.mark.asyncio
async def test_server_normalizes_future_version_to_v2(engine_factory, monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    agent = KollabACPAgent()
    _editor, client, server = _editor_pair(_router(agent))
    try:
        response = await client._conn.send_request("initialize", _initialize_params(3))
        assert response["protocolVersion"] == 2
    finally:
        await client.close()
        await server.close()
        await agent.shutdown()


@pytest.mark.asyncio
async def test_v2_new_session_prompt_and_turn_state(engine_factory, monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    agent = KollabACPAgent()
    editor, client, server = _editor_pair(_router(agent))
    try:
        initialized = await client.initialize(
            protocol_version=2,
            info=acp_v2.schema.Implementation(name="fake-editor", version="1"),
        )
        assert initialized.protocol_version == 2

        created = await client.new_session(cwd=str(tmp_path))
        engine = engine_factory.instances[-1]

        async def rpc(method, params):
            if method == "state.acp_submit":
                request_id = params["request_id"]
                engine.events.put_nowait(
                    {"request_id": request_id, "type": "token", "text": "hello from Kollab"}
                )
                engine.events.put_nowait(
                    {"request_id": request_id, "type": "turn_complete", "stop_reason": "end_turn"}
                )
                return {"accepted": True}
            return {}

        engine.daemon.rpc.call.side_effect = rpc
        response = await client.prompt(
            session_id=created.session_id,
            prompt=[acp_v2.schema.TextContentBlock(type="text", text="hello")],
        )

        updates = [update for session_id, update in editor.updates if session_id == created.session_id]
        assert response.message_id
        assert [update.session_update for update in updates] == [
            "user_message_chunk",
            "state_update",
            "agent_message_chunk",
            "state_update",
        ]
        assert updates[0].message_id == response.message_id
        assert updates[1].state == "running"
        assert updates[2].content.text == "hello from Kollab"
        assert updates[3].state == "idle"
        assert updates[3].stop_reason == "end_turn"
    finally:
        await client.close()
        await server.close()
        await agent.shutdown()
