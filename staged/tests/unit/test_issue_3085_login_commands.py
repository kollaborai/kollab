"""What a person sees and types for a shared ChatGPT login (#3085)."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from nacl.signing import SigningKey

from kollabor.commands.system_commands.handlers.login import LoginCommandHandler
from kollabor.panels.base import PanelError
from kollabor.panels.connect import ConnectPanel, login_summary
from kollabor.state.handlers import register_state_handlers
from kollabor_ai.oauth import OAuthTokens, OAuthTokenStorage, token_storage
from kollabor_rpc import RpcServer
from kollabor_rpc.models import RpcRequest
from plugins.altview.connect_altview import ConnectScreenState, connect_screen_lines
from plugins.hub.connect_guide import post_join_line
from plugins.hub.plugin import CONNECT_SUBCOMMANDS, HubPlugin
from plugins.hub.relay_agent import RelayAgentBridge, _MembershipEnrollmentBridge
from plugins.hub.relay_commands import ConnectSnapshot, JoinRequestRow, RelayCommands
from plugins.hub.relay_state import RelayError, RelayStateStore

SERVER = SigningKey(b"1" * 32).verify_key.encode().hex()
ROW = JoinRequestRow("receipt", "server", "abcd")


def snapshot(**change):
    base = {"network": "team", "domain": "example.com", "trust": "open", "device": "desk", "relay_online": True}
    return ConnectSnapshot(**{**base, **change})


def screen(**change):
    return "\n".join(connect_screen_lines(ConnectScreenState(snapshot=snapshot(**change)), 120))


# ---- the setting ----


def test_sharing_is_on_by_default_and_has_a_checkbox():
    assert HubPlugin.get_default_config()["plugins"]["hub"]["login_sync_enabled"] is True
    paths = [widget.get("config_path") for widget in HubPlugin.get_config_widgets()["widgets"]]
    assert "plugins.hub.login_sync_enabled" in paths
    assert "share" in [row.name for row in CONNECT_SUBCOMMANDS]


# ---- the Connect screens ----


@pytest.mark.parametrize(
    "login,text",
    [
        ("shared", "chatgpt (shared)"),
        ("local", "chatgpt, this computer only"),
        ("none", "none"),
        ("other_network", "chatgpt, shared by another network"),
        ("", ""),
    ],
)
@pytest.mark.asyncio
async def test_both_connect_screens_show_the_login_row(login, text):
    assert login_summary(login) == text
    wire = snapshot(login=login, login_refreshed_by="mac").to_wire()
    assert ConnectSnapshot.from_wire(json.loads(json.dumps(wire))) == snapshot(login=login, login_refreshed_by="mac")
    panel = await ConnectPanel().describe(SimpleNamespace(hub_connect_snapshot=AsyncMock(return_value=wire)), {})
    rows = {row["label"]: row["value"] for row in panel["summary"]}
    assert rows.get("Login", "") == text.replace("chatgpt", "ChatGPT").replace("none", "None")
    if text:
        assert text in screen(login=login)


@pytest.mark.asyncio
async def test_the_web_can_share_with_a_device_that_already_joined():
    wire = snapshot(login="local", login_without=("server", "phone")).to_wire()
    ctx = SimpleNamespace(
        hub_connect_snapshot=AsyncMock(return_value=wire),
        hub_connect=AsyncMock(return_value="chatgpt login shared with server"),
    )
    panel = ConnectPanel()
    field = (await panel.describe(ctx, {}))["controls"][-1]
    assert (field["path"], field["options"], field["value"]) == ("share_login", ["server", "phone"], "")
    done = await panel.act(ctx, "share_login", {"share_login": "server"})
    ctx.hub_connect.assert_awaited_once_with("share server")
    assert done["ok"] and done["message"] == "ChatGPT login shared with server"
    with pytest.raises(PanelError, match="Choose a device"):
        await panel.act(ctx, "share_login", {"share_login": "server --force"})
    assert ctx.hub_connect.await_count == 1
    ctx.hub_connect.return_value = "connect: server is not a member of this network"
    failed = await panel.act(ctx, "share_login", {"share_login": "server"})
    assert not failed["ok"] and failed["message"] == "Server is not a member of this network"
    wire["login_without"] = []
    assert [row["path"] for row in (await panel.describe(ctx, {}))["controls"]] == ["level", "name"]


def test_an_unknown_login_word_is_refused():
    with pytest.raises(ValueError):
        ConnectSnapshot.from_wire({**snapshot().to_wire(), "login": "eyJ"})


@pytest.mark.asyncio
async def test_a_join_request_can_be_accepted_with_the_login():
    assert "[a]ccept [s]hare login [r]eject" in screen(requests=(ROW,))
    decide = AsyncMock(return_value="")
    ctx = SimpleNamespace(
        hub_connect_snapshot=AsyncMock(return_value=snapshot(login="local", requests=(ROW,)).to_wire()),
        hub_connect_decide=decide,
    )
    panel = ConnectPanel()
    assert [action["id"] for action in (await panel.describe(ctx, {}))["row_actions"]] == ["accept", "share", "reject"]
    done = await panel.act(ctx, "share", {"enrollment_id": "receipt"})
    decide.assert_awaited_once_with("receipt", "share")
    assert done["ok"] and done["message"] == "Accepted server. The ChatGPT login is on its way there."
    decide.return_value = "this computer has no ChatGPT login to share"
    failed = await panel.act(ctx, "share", {"enrollment_id": "receipt"})
    assert not failed["ok"]
    assert failed["message"] == "Could not accept server: this computer has no ChatGPT login to share"


@pytest.mark.asyncio
async def test_the_daemon_takes_the_share_decision_and_no_other_word():
    state = SimpleNamespace(hub_connect_decide=AsyncMock(return_value=""))
    server = RpcServer()
    register_state_handlers(server, state)

    async def call(decision):
        params = {"enrollment_id": "receipt", "decision": decision}
        return await server.handle_request(RpcRequest(request_id="r", method="state.hub_connect_decide", params=params))

    await call("share")
    state.hub_connect_decide.assert_awaited_once_with("receipt", "share")
    await call("share it")
    assert state.hub_connect_decide.await_count == 1


@pytest.fixture(autouse=True)
def typed_by_a_person(monkeypatch):
    monkeypatch.setattr("plugins.hub.halt_runtime.tool_shell_refusal", lambda: "")


def bridge_with(sync, issuer):
    bridge = RelayAgentBridge.__new__(RelayAgentBridge)
    bridge.plugin = SimpleNamespace(_identity=SimpleNamespace(agent_id="k1"))
    bridge.login_sync = sync
    bridge._require_human_network_context = lambda _message: None
    bridge._local_agent = lambda _agent: None
    bridge._admit_refusal = lambda: None
    bridge._ensure_enrollment_issuer = lambda: issuer
    return bridge


@pytest.mark.asyncio
async def test_share_accepts_once_and_waits_for_the_device_to_land():
    issuer = SimpleNamespace(
        decide=AsyncMock(side_effect=lambda *_a, **_k: {"status": "accepted", "device_key": SERVER})
    )
    sync = SimpleNamespace(share_refusal=AsyncMock(return_value=""), share=AsyncMock(), forget=MagicMock())
    bridge = bridge_with(sync, issuer)
    assert await bridge.decide_enrollment_request("r", decision="share", source_agent="k1") == {"status": "accepted"}
    issuer.decide.assert_awaited_once_with("r", decision="accept")
    sync.share.assert_awaited_once_with(SERVER, joining=True)
    sync.forget.assert_not_called()
    await bridge.decide_enrollment_request("r", decision="accept", source_agent="k1")
    sync.forget.assert_called_once_with(SERVER)  # `a` alone shares nothing
    assert sync.share.await_count == 1


@pytest.mark.asyncio
async def test_nobody_is_accepted_when_there_is_no_login_to_share():
    issuer = SimpleNamespace(decide=AsyncMock())
    sync = SimpleNamespace(share_refusal=AsyncMock(return_value="no_login"))
    with pytest.raises(RelayError, match="this computer has no ChatGPT login to share"):
        await bridge_with(sync, issuer).decide_enrollment_request("r", decision="share", source_agent="k1")
    issuer.decide.assert_not_awaited()


@pytest.mark.asyncio
async def test_an_agents_shell_cannot_share_the_login(connect, monkeypatch):
    monkeypatch.setattr("plugins.hub.halt_runtime.tool_shell_refusal", lambda: "a person does this")
    assert await connect._run("share server", source_agent=None) == "a person does this"
    connect.sync.share.assert_not_awaited()
    issuer = SimpleNamespace(decide=AsyncMock())
    with pytest.raises(RelayError, match="a person does this"):
        await bridge_with(connect.sync, issuer).decide_enrollment_request("r", decision="share", source_agent="k1")
    issuer.decide.assert_not_awaited()


@pytest.mark.asyncio
async def test_a_second_network_never_touches_the_first_ones_login(tmp_path):
    issuer = SimpleNamespace(decide=AsyncMock(return_value={"status": "accepted", "device_key": SERVER}))
    first = SimpleNamespace(share=AsyncMock(), forget=MagicMock(), leave=AsyncMock())
    parent = bridge_with(first, issuer)
    parent.workspace = tmp_path
    view = _MembershipEnrollmentBridge(parent, SimpleNamespace(state_dir=tmp_path / "second"), None)
    view._enrollment_issuer = issuer
    assert view.login_sync is None  # /connect share, revoke, leave and rotate there find no login to touch
    with pytest.raises(RelayError, match="only on the network"):
        await view.decide_enrollment_request("r", decision="share", source_agent="k1")
    issuer.decide.assert_not_awaited()
    assert await view.decide_enrollment_request("r", decision="accept", source_agent="k1") == {"status": "accepted"}
    first.forget.assert_not_called()


def test_the_joined_line_says_how_a_login_gets_here():
    line = post_join_line("mac")
    assert line == (
        "Settings arrive sealed from mac. A ChatGPT login comes along only when a person there "
        "shares it; otherwise sign in here (/login, or Settings > Providers)."
    )


# ---- /connect ----


@pytest.fixture
def connect(tmp_path):
    sync = SimpleNamespace(
        share=AsyncMock(return_value="shared"),
        forget=MagicMock(return_value="holds"),
        leave=AsyncMock(return_value="holds"),
        clear=AsyncMock(return_value={"server": "holds"}),
        status=AsyncMock(return_value={"login": "shared", "refreshed_by": "mac"}),
    )
    names = SimpleNamespace(state=SimpleNamespace(peer_devices={SERVER: "server"}, peer_trust={}))
    bridge = SimpleNamespace(
        login_sync=sync, _state=lambda: names, network_name=lambda: "home-net",
        store=SimpleNamespace(revoke=lambda *_a: None), remote_agents=AsyncMock(return_value=[]),
    )
    (tmp_path / "work").mkdir()
    commands = RelayCommands(tmp_path / "work", state_dir=tmp_path / "relay", agent_bridge=bridge)
    commands.client.state.origin = "https://example.com"
    commands.client.state.network_name = "home-net"
    commands.client.state.approvals = [SERVER]
    commands.client._store.save()
    commands.sync = sync
    return commands


@pytest.mark.asyncio
async def test_connect_share(connect):
    assert await connect._run("share server", source_agent=None) == "chatgpt login shared with server"
    connect.sync.share.assert_awaited_once_with(SERVER)
    connect.sync.share.return_value = "not_member"
    assert await connect._run("share server", source_agent=None) == (
        "connect: server is not a member of this network"
    )
    assert await connect._run("share", source_agent=None) == "usage: /connect share <device>"
    assert "no known device matches 'nobody'" in await connect._run("share nobody", source_agent=None)
    connect.agent_bridge.login_sync = None
    assert "only on the network" in await connect._run("share server", source_agent=None)


@pytest.mark.asyncio
async def test_connect_revoke_says_who_still_holds_the_login(connect):
    line = (
        "server still holds the ChatGPT login. Sign in here again (/login, or Settings > Providers) to move "
        "home-net to a new one. If server was lost or stolen, first log out of all devices at chatgpt.com."
    )
    said = await connect._run("revoke server --here-only", source_agent=None)
    assert said.startswith("device revoked: server") and said.endswith(line)
    connect.client.state.approvals = [SERVER]
    connect.sync.forget.return_value = "sent"  # it got the login, or not: its answer was lost
    said = await connect._run("revoke server --here-only", source_agent=None)
    assert "server may still hold the ChatGPT login. Sign in here again" in said
    connect.sync.forget.return_value = ""
    assert "still holds" not in await connect._run("revoke server --here-only", source_agent=None)


@pytest.mark.asyncio
async def test_connect_leave_says_what_happened_to_the_login(connect):
    assert await connect._run("leave", source_agent=None) == (
        "Left home-net. The ChatGPT login stays with the network; "
        "sign in here for one of your own (/login, or Settings > Providers)."
    )
    connect.client.state.origin = "https://example.com"
    connect.sync.leave.return_value = "sent"  # a device was sent it and never answered
    assert await connect._run("leave", source_agent=None) == (
        "Left home-net. Another device may hold the ChatGPT login, so it was removed here; "
        "sign in here for one of your own (/login, or Settings > Providers)."
    )
    connect.client.state.origin = "https://example.com"
    connect.sync.leave.return_value = ""
    assert await connect._run("leave", source_agent=None) == (
        "left the network; this device can join another with a code"
    )


@pytest.mark.asyncio
async def test_connect_rotate_stops_sharing_first(connect, monkeypatch):
    monkeypatch.setattr(connect, "_discover", AsyncMock(return_value=(SimpleNamespace(), None, (), None)))
    monkeypatch.setattr(connect, "_relay_url", lambda _result: "wss://example.com")
    monkeypatch.setattr(connect, "_attach", AsyncMock(return_value="connected"))
    said = await connect._run("rotate", source_agent=None)
    connect.sync.clear.assert_awaited_once()
    assert said.startswith("connected\nserver still holds the ChatGPT login.")


def test_the_list_survives_a_restart_and_a_new_room_forgets_it(connect, tmp_path):
    client = connect.client
    group = {"identity": "p", "devices": {SERVER: "holds"}, "mine": [SERVER], "proven": False, "version": "v"}
    client.remember_login(group, ["other_network"])
    kept = RelayStateStore(tmp_path / "work", tmp_path / "relay").state
    assert (kept.login_group, kept.login_told) == (group, ["other_network"])
    assert "holds" not in repr(kept)
    client.rotate_room()
    kept = RelayStateStore(tmp_path / "work", tmp_path / "relay").state
    assert (kept.login_group, kept.login_told) == ({}, [])


@pytest.mark.parametrize(
    "change", [{"devices": {"x": "holds"}}, {"devices": {SERVER: "?"}}, {"mine": "all"}, {"proven": 1}]
)
def test_a_damaged_list_is_refused(connect, tmp_path, change):
    group = {"identity": "p", "devices": {}, "mine": [], "proven": False, "version": "v", **change}
    connect.client.state.login_group = group
    with pytest.raises(RelayError):
        connect.client._store.save()
        RelayStateStore(tmp_path / "work", tmp_path / "relay")


# ---- /login ----


@pytest.fixture
def login(tmp_path, monkeypatch):
    monkeypatch.setattr(token_storage, "get_config_directory", lambda: tmp_path)
    monkeypatch.setattr(token_storage, "get_config_directory_candidates", lambda: [tmp_path])
    state = SimpleNamespace(hub_connect_snapshot=AsyncMock(return_value={"login_refreshed_by": "mac"}))
    bus = SimpleNamespace(get_service=lambda name: state if name == "state_service" else None)
    handler = LoginCommandHandler(MagicMock(), bus)
    return SimpleNamespace(handler=handler, storage=OAuthTokenStorage(), state=state)


@pytest.mark.asyncio
async def test_login_status_names_the_refresher(login):
    assert "chatgpt: not authenticated" in (await login.handler._show_status()).message
    await login.storage.store_tokens("openai", OAuthTokens("access", "refresh", 0))
    assert "chatgpt: expired (will auto-refresh on next use)" in (await login.handler._show_status()).message
    await login.storage.claim_shared_by("openai", SERVER)
    assert (await login.handler._show_status()).message.endswith("chatgpt: shared, refreshed by mac")
    login.state.hub_connect_snapshot.side_effect = RuntimeError
    assert (await login.handler._show_status()).message.endswith("chatgpt: shared")


@pytest.mark.asyncio
async def test_logout_keeps_shared_records_out_and_says_who_keeps_the_login(login):
    await login.storage.store_tokens("openai", OAuthTokens("access", "refresh", 0))
    assert (await login.handler._logout()).message == "Logged out on this computer."
    assert login.storage.is_off("openai")
    await login.storage.store_tokens("openai", OAuthTokens("access", "refresh", 0))
    await login.storage.claim_shared_by("openai", SERVER)
    assert (await login.handler._logout()).message == (
        "Logged out on this computer. The other devices keep the ChatGPT login; "
        "to end it everywhere, log out of all devices at chatgpt.com."
    )
    assert (await login.handler._logout()).message == "no ChatGPT login to remove"
