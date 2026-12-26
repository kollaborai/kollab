"""Remote MCP authorization over an approved PhoneLink transport."""

import asyncio
import base64
import json
import logging
import secrets
from types import SimpleNamespace

import pytest
from kollabor_engine.mcp_remote_authorization import RemoteMCPAuthorizationBroker
from kollabor_engine.routes.sessions import router

from kollabor.state.handlers import register_state_handlers
from kollabor.state.local import LocalStateService
from kollabor.state.remote import RemoteStateService
from kollabor_agent import mcp_integration
from kollabor_rpc import RpcCallerContext, RpcServer
from plugins.hub.relay_client import RelayClient
from tests.unit.test_phone_link import secure_phone, setup_link  # noqa: F401


async def _post(packet, path, body=None):
    payload = b"" if body is None else json.dumps(body).encode()
    identifier = secrets.token_hex(16)
    headers = [] if body is None else [["content-type", "application/json"]]
    assert (await packet(op="start", id=identifier, method="POST", path=path, headers=headers, size=len(payload)))["ok"]
    if payload:
        await packet(op="write", id=identifier, offset=0, data=base64.b64encode(payload).decode())
    await packet(op="run", id=identifier)
    header = await packet(op="read", id=identifier)
    data = bytearray()
    while True:
        event = await packet(op="read", id=identifier)
        if event["type"] == "end":
            break
        assert event["type"] == "data"
        data.extend(base64.b64decode(event["data"]))
    return header["status"], json.loads(data)


@pytest.mark.asyncio
async def test_phone_authorization_crosses_encrypted_transport_and_rpc(setup_link, monkeypatch, tmp_path, caplog):  # noqa: F811
    caplog.set_level(logging.DEBUG)
    callback = "https://callback.example/mcp/return"
    challenge = (
        "https://issuer.example/authorize?state=fixture-private-state&"
        "redirect_uri=https%3A%2F%2Fcallback.example%2Fmcp%2Freturn"
    )
    monkeypatch.setenv("KOLLAB_MCP_REMOTE_CALLBACK_URI", callback)
    monkeypatch.setenv("KOLLAB_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setattr(mcp_integration.MCPIntegration, "_load_mcp_config", lambda _self: None)
    original = mcp_integration.MCPAuthorization
    authorizations = []

    def authorization(*args, **kwargs):
        result = original(*args, **kwargs)
        authorizations.append(result)
        return result

    class Connection:
        def __init__(self, *_args, **_kwargs):
            self.initialized = False

        async def close(self):
            self.initialized = False

    monkeypatch.setattr(mcp_integration, "MCPAuthorization", authorization)
    monkeypatch.setattr(mcp_integration, "MCPHttpConnection", Connection)
    integration = mcp_integration.MCPIntegration(workspace=tmp_path)
    integration.mcp_servers["fixture"] = {"type": "http", "url": "https://server.example/mcp"}

    async def connect(server, _url, connection_override=None):
        auth = authorizations[-1]
        await auth._redirect(challenge)
        result = await auth._receive_callback()
        assert result.code == "fixture-private-code" and result.state == "fixture-private-state"
        connection_override.initialized = True
        integration.server_connections[server] = connection_override
        integration._active_connections.add(connection_override)
        return []

    integration._connect_and_list_tools = connect
    local = LocalStateService.__new__(LocalStateService)
    local._llm_service = SimpleNamespace(mcp_integration=integration)
    rpc = RpcServer()
    register_state_handlers(rpc, local)

    class Bridge:
        async def call(self, name, params, timeout=None):
            result = await rpc.handle_wire(
                {"action": "rpc_request", "request_id": "fixture", "method": name, "params": params},
                caller_context=RpcCallerContext.from_unix_peer(501),
            )
            assert result["error"] is None
            return result["result"]

    session = SimpleNamespace(state=RemoteStateService(Bridge()), _mcp_lock=asyncio.Lock())
    broker = RemoteMCPAuthorizationBroker(callback, {"agent": session}.get)
    manager, offer, _host, _phone, wire, _ = setup_link
    manager.app.include_router(router)
    manager.app.state.mcp_remote_authorization = broker
    path = "/sessions/agent/mcp/fixture/authorization/remote"
    try:
        packet = await secure_phone(setup_link)
        status, started = await _post(packet, path)
        assert status == 200 and started["status"] == "authorization_required"
        complete_path = f"{path}/{started['attempt_id']}/complete"
        payload = {"state": "wrong-state", "code": "fixture-private-code"}
        assert (await _post(packet, complete_path, payload))[0] == 409
        payload["state"] = "fixture-private-state"

        other_offer = await manager.offer("Other phone")
        other_host = manager.clients[other_offer["id"]]
        other_phone = RelayClient(tmp_path / "other-phone", state_dir=tmp_path / "other-identity")
        other_phone.state.room = other_host.state.room
        other_phone.approve(other_host.public_key)
        wire.add(other_phone)
        other_host._peers[other_phone.public_key] = other_phone._session_id
        other_phone._peers[other_host.public_key] = other_host._session_id
        other_packet = await secure_phone((manager, other_offer, other_host, other_phone, wire, None))
        assert (await _post(other_packet, complete_path, payload))[0] == 409

        assert await _post(packet, complete_path, payload) == (200, {"status": "connected"})
        assert integration.server_connections["fixture"].initialized
        assert (await _post(packet, complete_path, payload))[0] == 409

        integration.mcp_servers["fixture2"] = {"type": "http", "url": "https://server.example/mcp"}
        second_path = "/sessions/agent/mcp/fixture2/authorization/remote"
        status, pending = await _post(packet, second_path)
        assert status == 200 and pending["status"] == "authorization_required"
        context = manager._read_contexts[offer["id"]]
        await manager.revoke(offer["id"])
        await asyncio.gather(*tuple(manager._mcp_auth_revocations))
        assert context.revoked and pending["attempt_id"] not in broker._attempts
        revoked_path = f"{second_path}/{pending['attempt_id']}/complete"
        assert (await _post(other_packet, revoked_path, payload))[0] == 409
        assert "fixture2" not in integration.server_connections

        assert "fixture-private-code" not in json.dumps(wire.sent)
        assert "fixture-private-state" not in json.dumps(wire.sent)
        assert "fixture-private-code" not in caplog.text
        assert "fixture-private-state" not in caplog.text
    finally:
        await broker.close()
        await integration.shutdown()
