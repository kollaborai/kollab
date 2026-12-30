"""One-click join must return a pending receipt from either chat in a folder."""

import asyncio
import os
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from kollabor_engine.routes import panels

from kollabor.state.handlers import register_state_handlers
from kollabor.state.local import LocalStateService
from kollabor.state.remote import RemoteStateService
from kollabor_rpc.models import RpcRequest
from kollabor_rpc.server import RpcServer
from plugins.hub import enrollment_client, messenger, relay_agent
from plugins.hub.plugin import HubPlugin
from plugins.hub.relay_owner import RelayOwnerError

CODE = "ABCD-2345"
OFFER_ID = "0f" * 16
UNJOINED = {"toolbar_actions": [{"id": "new_network"}, {"id": "join"}]}
CONNECTED = {
    "summary": [
        {"label": "Network", "value": "test-net  via relay.example"},
        {"label": "Connection", "value": "Connected"},
    ],
}


class StateRpc:
    def __init__(self, server):
        self.server = server

    async def call(self, method, params, timeout):
        response = await self.server.handle_request(RpcRequest("test", method, params, timeout))
        assert response.is_success
        return response.result


def joining_chat(session_id, folder, *, owns_relay, owner_socket, approved, monkeypatch):
    hub = HubPlugin.__new__(HubPlugin)
    hub._identity = SimpleNamespace(agent_id=session_id)
    hub._rpc_server = RpcServer()
    bridge = relay_agent.RelayAgentBridge.__new__(relay_agent.RelayAgentBridge)
    bridge.plugin = hub
    bridge.commands = object() if owns_relay else None
    bridge.owner = SimpleNamespace(owner=lambda: {"socket_path": owner_socket()})
    monkeypatch.setattr(bridge, "_ensure_owner", AsyncMock())
    monkeypatch.setattr(bridge, "_local_agent", lambda _agent_id: None)
    monkeypatch.setattr(bridge, "_require_human_network_context", lambda _message: None)
    hub._relay_agent = bridge
    hub._relay_commands = bridge.commands
    hub._start_relay_agent = AsyncMock()
    hub._rpc_server.register("relay.enroll_device", bridge._rpc_enroll_device)

    local = LocalStateService(None, None, event_bus=SimpleNamespace(get_service=lambda _name: hub))
    register_state_handlers(hub._rpc_server, local)
    state = RemoteStateService(StateRpc(hub._rpc_server))

    async def get_panel(_panel, _params):
        return CONNECTED if approved.is_set() else UNJOINED

    monkeypatch.setattr(state, "get_panel", get_panel)
    session = SimpleNamespace(session_id=session_id, alive=True, workspace=folder, device="", state=state)
    return session, hub


@pytest.mark.asyncio
@pytest.mark.parametrize("selected", ["sibling", "owner"])
async def test_one_click_from_either_chat_joins_the_folder_once(selected, tmp_path, monkeypatch):
    submitted, approved = asyncio.Event(), asyncio.Event()

    async def enroll(_commands, domain, code, *, on_submitted=None):
        assert (domain, code) == ("relay.example", CODE)
        submitted.set()
        if on_submitted is not None:
            on_submitted()
        await approved.wait()
        return {"status": "approved"}

    async def snapshot():
        rows = [{"offer_id": "1e" * 16, "enrollment_id": "other-request"}]
        if submitted.is_set():
            rows.append({"offer_id": OFFER_ID, "enrollment_id": "our-request"})
        return {"domain": "relay.example", "requests": rows}

    async def accept(enrollment_id, decision):
        assert (enrollment_id, decision) == ("our-request", "accept")
        approved.set()
        return ""

    issue_offer = AsyncMock(return_value={"status": "offered", "offer_id": OFFER_ID, "code": CODE})
    accept_request = AsyncMock(side_effect=accept)
    issuer = SimpleNamespace(
        session_id="issuer",
        alive=True,
        workspace=str(tmp_path / "home"),
        device="",
        state=SimpleNamespace(
            get_panel=AsyncMock(return_value=CONNECTED),
            hub_connect_snapshot=snapshot,
            hub_enrollment_offer=issue_offer,
            hub_connect_decide=accept_request,
        ),
    )
    with tempfile.TemporaryDirectory(prefix="join3888-", dir="/tmp" if os.name != "nt" else None) as socket_dir:
        monkeypatch.setattr(messenger, "get_socket_dir", lambda: Path(socket_dir))
        folder = str(tmp_path / "project")
        owner, hub = joining_chat(
            "owner",
            folder,
            owns_relay=True,
            owner_socket=lambda: "",
            approved=approved,
            monkeypatch=monkeypatch,
        )
        server = messenger.AgentSocketServer(
            "owner",
            AsyncMock(),
            on_connect_proxy=hub._handle_connect_proxy,
        )
        server._rpc_server = hub._rpc_server
        path = await server.start()
        sibling, _ = joining_chat(
            "sibling",
            folder,
            owns_relay=False,
            owner_socket=lambda: path,
            approved=approved,
            monkeypatch=monkeypatch,
        )
        monkeypatch.setattr(enrollment_client, "enroll_device", enroll)
        monkeypatch.setattr(
            panels,
            "get_session_registry",
            lambda: {
                "issuer": issuer,
                "owner": owner,
                "sibling": sibling,
            },
        )
        monkeypatch.setattr(panels, "_network_owner_counts", AsyncMock(return_value=True))
        monkeypatch.setattr(panels, "_POLL_SECONDS", 0)

        # Turn the original blocking RPC into an immediate error once its real
        # handler has submitted. The test never waits for its 60-second timeout.
        original_rpc = relay_agent.local_relay_rpc

        async def stop_after_submission(*args, **kwargs):
            call = asyncio.create_task(original_rpc(*args, **kwargs))
            try:
                await submitted.wait()
                raise RelayOwnerError("relay local RPC timed out")
            finally:
                call.cancel()
                await asyncio.gather(call, return_exceptions=True)

        monkeypatch.setattr(relay_agent, "local_relay_rpc", stop_after_submission)
        app = FastAPI()
        app.include_router(panels.router)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            try:
                for chat in ("owner", "sibling"):
                    response = await client.get(f"/sessions/{chat}/panels/connect")
                    assert response.json()["toolbar_actions"][0]["id"] == "use_computer_network:issuer"

                async with asyncio.timeout(5):
                    response = await client.post(
                        f"/sessions/{selected}/panels/connect/actions/use_computer_network:issuer",
                        json={},
                    )
                assert response.status_code == 200, response.text
                assert response.json()["message"] == "Joined test-net."
                assert CODE not in response.text
                issue_offer.assert_awaited_once_with("relay.example")
                accept_request.assert_awaited_once_with("our-request", "accept")

                for chat in ("owner", "sibling"):
                    panel = await client.get(f"/sessions/{chat}/panels/connect")
                    assert {"label": "Connection", "value": "Connected"} in panel.json()["summary"]
            finally:
                approved.set()
                await server.stop()


@pytest.mark.asyncio
async def test_two_chats_cannot_start_two_joins_for_one_folder(tmp_path, monkeypatch):
    started, release = asyncio.Event(), asyncio.Event()

    async def join(_session, _owner_id):
        started.set()
        await release.wait()
        return {"ok": True}

    operation = AsyncMock(side_effect=join)
    monkeypatch.setattr(panels, "_join_computer_network", operation)
    owner = SimpleNamespace(session_id="owner", workspace=str(tmp_path))
    sibling = SimpleNamespace(session_id="sibling", workspace=str(tmp_path))

    async with asyncio.TaskGroup() as group, asyncio.timeout(5):
        running = group.create_task(panels._use_computer_network(sibling, "issuer"))
        await started.wait()
        duplicate = await panels._use_computer_network(owner, "issuer")
        assert duplicate["message"] == "This folder is already joining a network."
        release.set()
        assert (await running)["ok"]
    operation.assert_awaited_once_with(sibling, "issuer")
