"""Experimental sign-in removal drains only the intended local sessions."""

import asyncio
import os
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI
from kollabor_engine import server as engine_server
from kollabor_engine.daemon_pool import DaemonHandle
from kollabor_engine.routes import mcp

import kollabor_agent.mcp_integration as integration_module
import kollabor_agent.mcp_oauth_storage as storage_module
import kollabor_ai.oauth.token_storage as token_storage
from kollabor.state.handlers import register_state_handlers
from kollabor.state.local import LocalStateService
from kollabor.state.remote import RemoteStateService
from kollabor_agent.mcp_connection_lease import MCPConnectionBusy, MCPConnectionRegistry
from kollabor_rpc import RpcCallerContext, RpcServer
from kollabor_rpc.errors import RpcTimeoutError
from kollabor_tui.display_tap import DisplayTap
from plugins.hub.messenger import AgentSocketServer


@pytest.fixture
async def context(monkeypatch, tmp_path):
    vault, sessions, integrations = {}, {}, []
    monkeypatch.setenv("KOLLAB_MCP_FORGET_EXPERIMENTAL", "1")
    monkeypatch.setattr(mcp, "GLOBAL_MCP_DIR", tmp_path / "mcp")
    monkeypatch.setattr(mcp, "GLOBAL_MCP_CONFIG", tmp_path / "mcp" / "mcp_settings.json")
    monkeypatch.setattr(mcp, "get_config_directory", lambda: tmp_path)
    monkeypatch.setattr(integration_module, "get_config_directory", lambda: tmp_path)
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path / "oauth")
    monkeypatch.setattr(engine_server, "get_session_registry", lambda: sessions)
    monkeypatch.setattr(integration_module.MCPIntegration, "_load_mcp_config", lambda _self: None)
    monkeypatch.setattr(storage_module, "read_credential_copies_checked",
                        lambda key, *, require_keyring=False: (True, (vault.get(key), None), bool(require_keyring)))
    monkeypatch.setattr(storage_module, "_keyring_set", lambda key, value: vault.__setitem__(key, value) or True)
    monkeypatch.setattr(storage_module, "write_inventory_checked",
                        lambda key, value, *, use_keyring: vault.__setitem__(key, value) or True)
    monkeypatch.setattr(storage_module, "delete_credential_checked", lambda key: vault.pop(key, None) is not False)
    app = FastAPI()
    app.include_router(mcp.router)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://engine") as client:
        try:
            yield client, vault, sessions, integrations, tmp_path
        finally:
            await asyncio.gather(*(integration.shutdown() for integration in integrations), return_exceptions=True)


async def create_registered(client):
    endpoint = "https://fixture.invalid/mcp"
    added = await client.post("/mcp/servers", json={"name": "fixture", "type": "http", "url": endpoint})
    assert added.status_code == 201
    revision = (await client.get("/mcp/servers")).json()["servers"]["fixture"]["connection_revision"]
    response = await client.put("/mcp/servers/fixture/client-registration", json={
        "revision": revision, "issuer": "https://fixture.invalid/auth", "client_id": "fixture-client",
        "client_secret": "fixture-secret", "token_endpoint_auth_method": "client_secret_basic",
    })
    assert response.status_code == 200
    return endpoint, response.json()["config"]["connection_revision"]


async def add_session(context, name, endpoint):
    _client, _vault, sessions, integrations, root = context
    integration = integration_module.MCPIntegration(workspace=root)
    integration.mcp_servers["fixture"] = {"type": "http", "url": endpoint, "enabled": True}

    class Connection:
        url = endpoint
        server_name = "fixture"
        initialized = True

        def __init__(self):
            self.close = AsyncMock()

    connection = Connection()
    lease = await MCPConnectionRegistry(root / "oauth", "fixture", endpoint).acquire()
    integration.server_connections["fixture"] = connection
    integration._active_connections.add(connection)
    integration._remember_mcp_connection_lease(connection, lease)
    state = LocalStateService.__new__(LocalStateService)
    state._llm_service = SimpleNamespace(mcp_integration=integration)
    daemon = SimpleNamespace(state=state)
    sessions[name] = SimpleNamespace(device="", alive=True, state=state, daemon=daemon,
                                     _mcp_lock=asyncio.Lock(), mcp_server_names=["fixture"])
    integrations.append(integration)
    return integration, connection


@pytest.mark.asyncio
async def test_removal_stops_matching_session_but_not_same_name_other_endpoint(context):
    client, vault, sessions, _integrations, _root = context
    endpoint, revision = await create_registered(client)
    target, target_connection = await add_session(context, "target", endpoint)
    other, other_connection = await add_session(context, "other", "https://project.invalid/mcp")
    vault["unrelated"] = "keep"
    response = await client.post("/mcp/servers/fixture/forget-authorization", json={"revision": revision})
    assert response.status_code == 200
    assert "fixture" not in target.server_connections
    assert other.server_connections["fixture"] is other_connection
    target_connection.close.assert_awaited_once()
    other_connection.close.assert_not_awaited()
    assert sessions["target"].mcp_server_names == []
    assert sessions["other"].mcp_server_names == ["fixture"]
    assert vault == {"unrelated": "keep"}


@pytest.mark.asyncio
async def test_removal_drains_matching_session_through_daemon_rpc(context):
    client, vault, sessions, _integrations, _root = context
    endpoint, revision = await create_registered(client)
    integration, connection = await add_session(context, "agent", endpoint)
    local = sessions["agent"].state
    rpc_server = RpcServer()
    register_state_handlers(rpc_server, local, daemon_image="image-a")

    class Bridge:
        async def call(self, method, params, timeout=None):
            response = await rpc_server.handle_wire(
                {"action": "rpc_request", "request_id": "fixture", "method": method, "params": params},
                caller_context=RpcCallerContext.from_unix_peer(501),
            )
            return response["result"]

    remote = RemoteStateService(Bridge(), daemon_image="image-a")
    sessions["agent"].state = remote
    sessions["agent"].daemon.state = remote
    sessions["agent"].daemon._daemon_image = "image-a"
    response = await client.post("/mcp/servers/fixture/forget-authorization", json={"revision": revision})
    assert response.status_code == 200
    assert "fixture" not in integration.server_connections
    connection.close.assert_awaited_once()
    assert not vault


@pytest.mark.skipif(os.name == "nt", reason="Unix socket transport fixture")
@pytest.mark.asyncio
async def test_removal_drains_through_attached_agent_socket(context, monkeypatch):
    client, vault, sessions, _integrations, _root = context
    endpoint, revision = await create_registered(client)
    integration, connection = await add_session(context, "agent", endpoint)
    rpc_server = RpcServer()
    register_state_handlers(rpc_server, sessions["agent"].state, daemon_image="fixture-image")
    socket_dir = Path(tempfile.mkdtemp(prefix="k3467sock-", dir="/tmp"))
    monkeypatch.setattr("plugins.hub.messenger.get_socket_dir", lambda: socket_dir)

    async def on_message(_message):
        pass

    server = AgentSocketServer(agent_id="fixture-image", on_message=on_message)
    server._rpc_server = rpc_server
    server._display_tap = DisplayTap(history_size=10)
    handle = DaemonHandle("fixture-session", "fixture-agent", None)
    try:
        path = await server.start()
        await handle.connect(path)
        assert handle._daemon_image == "fixture-image"
        sessions["agent"].state = handle.state
        sessions["agent"].daemon = handle
        response = await client.post("/mcp/servers/fixture/forget-authorization", json={"revision": revision})
        assert response.status_code == 200
        assert "fixture" not in integration.server_connections
        connection.close.assert_awaited_once()
        assert not vault
    finally:
        await handle.close(stop_process=False)
        await server.stop()
        socket_dir.rmdir()


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [TimeoutError("private fixture"), RpcTimeoutError("private fixture")])
async def test_unconfirmed_stop_keeps_all_credentials(context, error):
    client, vault, sessions, _integrations, _root = context
    _endpoint, revision = await create_registered(client)
    before = dict(vault)
    state = SimpleNamespace(disconnect_mcp_identity=AsyncMock(side_effect=error))
    sessions["agent"] = SimpleNamespace(device="", alive=True, state=state, daemon=SimpleNamespace(state=state),
                                        _mcp_lock=asyncio.Lock(), mcp_server_names=["fixture"])
    response = await client.post("/mcp/servers/fixture/forget-authorization", json={"revision": revision})
    assert response.status_code == 409
    assert "private fixture" not in response.text
    assert vault == before


@pytest.mark.asyncio
async def test_cancel_during_stop_holds_gate_until_stop_finishes(context):
    client, vault, sessions, _integrations, root = context
    endpoint, revision = await create_registered(client)
    before = dict(vault)
    entered, release = asyncio.Event(), asyncio.Event()

    async def stop(*_args):
        entered.set()
        await release.wait()
        return "unrelated"

    state = SimpleNamespace(disconnect_mcp_identity=stop)
    sessions["agent"] = SimpleNamespace(device="", alive=True, state=state, daemon=SimpleNamespace(state=state),
                                        _mcp_lock=asyncio.Lock(), mcp_server_names=["fixture"])
    registry = MCPConnectionRegistry(root / "oauth", "fixture", endpoint)
    task = asyncio.create_task(client.post("/mcp/servers/fixture/forget-authorization", json={"revision": revision}))
    try:
        await asyncio.wait_for(entered.wait(), 30)
        task.cancel()
        with pytest.raises(MCPConnectionBusy):
            await registry.acquire()
        assert not task.done()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert vault == before
    finally:
        release.set()
        await asyncio.gather(task, return_exceptions=True)
    async with registry.connection():
        pass


@pytest.mark.asyncio
async def test_replaced_session_keeps_all_credentials(context):
    client, vault, sessions, _integrations, _root = context
    _endpoint, revision = await create_registered(client)
    before = dict(vault)

    async def stop(*_args):
        sessions["agent"] = SimpleNamespace(device="", alive=False)
        return "unrelated"

    state = SimpleNamespace(disconnect_mcp_identity=stop)
    sessions["agent"] = SimpleNamespace(device="", alive=True, state=state, daemon=SimpleNamespace(state=state),
                                        _mcp_lock=asyncio.Lock(), mcp_server_names=["fixture"])
    response = await client.post("/mcp/servers/fixture/forget-authorization", json={"revision": revision})
    assert response.status_code == 503
    assert vault == before


@pytest.mark.asyncio
async def test_changed_daemon_image_keeps_all_credentials(context):
    client, vault, sessions, _integrations, _root = context
    _endpoint, revision = await create_registered(client)
    before = dict(vault)
    daemon = SimpleNamespace(_daemon_image="image-a", pid=123, process_started_at=1)

    async def stop(*_args):
        daemon._daemon_image = "image-b"
        return "unrelated"

    state = SimpleNamespace(disconnect_mcp_identity=stop)
    daemon.state = state
    sessions["agent"] = SimpleNamespace(device="", alive=True, state=state, daemon=daemon,
                                        _mcp_lock=asyncio.Lock(), mcp_server_names=["fixture"])
    response = await client.post("/mcp/servers/fixture/forget-authorization", json={"revision": revision})
    assert response.status_code == 503
    assert vault == before


@pytest.mark.asyncio
async def test_remote_device_session_is_not_disconnected(context):
    client, vault, sessions, _integrations, _root = context
    _endpoint, revision = await create_registered(client)
    stop = AsyncMock()
    sessions["remote"] = SimpleNamespace(device="other-device", alive=True,
                                         state=SimpleNamespace(disconnect_mcp_identity=stop))
    response = await client.post("/mcp/servers/fixture/forget-authorization", json={"revision": revision})
    assert response.status_code == 200
    stop.assert_not_awaited()
    assert not vault


@pytest.mark.asyncio
async def test_concurrent_settings_change_keeps_all_credentials(context):
    client, vault, sessions, _integrations, _root = context
    _endpoint, revision = await create_registered(client)
    before = dict(vault)

    async def stop(*_args):
        def update():
            from kollabor_agent.mcp_config_store import mcp_config_lock

            with mcp_config_lock(mcp.GLOBAL_MCP_DIR):
                config = mcp._load_mcp_config()
                config["servers"]["fixture"]["description"] = "changed by another writer"
                mcp._save_mcp_config(config)

        await asyncio.to_thread(update)
        return "unrelated"

    state = SimpleNamespace(disconnect_mcp_identity=stop)
    sessions["agent"] = SimpleNamespace(device="", alive=True, state=state, daemon=SimpleNamespace(state=state),
                                        _mcp_lock=asyncio.Lock(), mcp_server_names=["fixture"])
    response = await client.post("/mcp/servers/fixture/forget-authorization", json={"revision": revision})
    assert response.status_code == 409
    assert vault == before
