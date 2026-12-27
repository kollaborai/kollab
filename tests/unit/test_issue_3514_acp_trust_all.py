"""Trust All stops ACP permission prompts, and leaving it narrows the adapter again (#3514)."""
import asyncio
from types import SimpleNamespace

import pytest

from kollabor.application import TerminalLLMChat
from kollabor.llm.acp_bridge import ACPProfile, ACPRunner
from kollabor.llm.acp_orchestrator import ACPOrchestrator
from kollabor.state.local import LocalStateService
from kollabor_agent.permissions.manager import PermissionManager
from kollabor_events.permissions_models import ApprovalMode

CLAUDE = ["default", "acceptEdits", "plan", "dontAsk", "bypassPermissions"]
CODEX = ["read-only", "workspace-write", "agent", "agent-full-access"]


class Connection:
    """Records set_session_mode calls; a test can hold one open with `gate`."""

    def __init__(self):
        self.calls = []
        self.sent = asyncio.Queue()
        self.gate = None

    async def set_session_mode(self, *, session_id, mode_id):
        self.calls.append(mode_id)
        self.sent.put_nowait(mode_id)
        if self.gate is not None:
            await self.gate.wait()

    async def next(self):
        return await asyncio.wait_for(self.sent.get(), 5)


class Bus:
    def __init__(self, manager):
        self.manager = manager
        self.notices = []
        display = SimpleNamespace(display_system_message=self.notices.append)
        self.llm = SimpleNamespace(message_display_service=display)

    def get_service(self, name):
        return {"permission_manager": self.manager, "llm_service": self.llm}.get(name)


@pytest.fixture
def make_manager(monkeypatch):
    monkeypatch.setattr(PermissionManager, "_load_project_approvals", lambda self: None)

    def make(mode):
        manager = PermissionManager(
            config={"kollabor": {"permissions": {"approval_mode": mode.name.lower()}}},
            risk_assessor=None,
            event_bus=None,
        )
        assert manager.approval_mode == mode
        return manager

    return make


async def session(manager, offered, *, profile="claude-code", current="default", override=None):
    """An orchestrator whose live runner has been through session setup."""
    orchestrator = ACPOrchestrator(Bus(manager))
    runner = ACPRunner(
        ACPProfile(name=profile, command=("fake",), session_mode=override),
        remember_options=False,
    )
    runner.session_id = "session-1"
    runner._connection = Connection()
    runner.session_modes = {
        "currentModeId": current,
        "availableModes": [{"id": name, "name": name} for name in offered],
    }
    runner.session_mode = current
    orchestrator._runner = runner
    await orchestrator._apply_session_mode(runner)
    while not runner._connection.sent.empty():
        runner._connection.sent.get_nowait()
    return orchestrator, runner, runner._connection


# Producer 1: only codex-cli was ever widened.


@pytest.mark.asyncio
@pytest.mark.parametrize("profile,offered,expected", [
    ("claude-code", CLAUDE, "bypassPermissions"),
    ("my-claude", CLAUDE, "bypassPermissions"),
    ("codex-cli", CODEX, "agent-full-access"),
    ("my-codex", CODEX, "agent-full-access"),
])
async def test_trust_all_requests_widest_advertised_mode(make_manager, profile, offered, expected):
    _, runner, connection = await session(
        make_manager(ApprovalMode.TRUST_ALL), offered, profile=profile, current=offered[0]
    )
    assert connection.calls == [expected]
    assert runner.session_mode == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("profile,offered,expected", [
    ("claude-code", CLAUDE, "acceptEdits"),
    ("codex-cli", CODEX, "workspace-write"),
])
async def test_auto_approve_edits_requests_edit_accepting_mode(make_manager, profile, offered, expected):
    _, _, connection = await session(
        make_manager(ApprovalMode.AUTO_APPROVE_EDITS), offered, profile=profile, current=offered[0]
    )
    assert connection.calls == [expected]


@pytest.mark.asyncio
async def test_mode_that_is_not_advertised_is_never_requested(make_manager):
    orchestrator, runner, connection = await session(
        make_manager(ApprovalMode.TRUST_ALL), ["default", "plan"]
    )
    assert connection.calls == []
    assert runner.session_mode == "default"
    assert any("bypassPermissions" in notice for notice in orchestrator.event_bus.notices)


# Producer 2: a change of Approval Mode never reached a live session.


@pytest.mark.asyncio
@pytest.mark.parametrize("profile,offered,start,wide,edits,strict", [
    ("claude-code", CLAUDE, "default", "bypassPermissions", "acceptEdits", "default"),
    ("codex-cli", CODEX, "agent", "agent-full-access", "workspace-write", "read-only"),
])
async def test_live_change_widens_and_narrows_again(
    make_manager, profile, offered, start, wide, edits, strict
):
    manager = make_manager(ApprovalMode.DEFAULT)
    _, runner, connection = await session(manager, offered, profile=profile, current=start)
    assert connection.calls == []

    for mode, expected in (
        (ApprovalMode.TRUST_ALL, wide),
        (ApprovalMode.DEFAULT, start),
        (ApprovalMode.TRUST_ALL, wide),
        (ApprovalMode.AUTO_APPROVE_EDITS, edits),
        (ApprovalMode.DEFAULT, start),
        (ApprovalMode.TRUST_ALL, wide),
        (ApprovalMode.CONFIRM_ALL, strict),
    ):
        manager.set_approval_mode(mode, persist=False)
        assert await connection.next() == expected, mode


@pytest.mark.asyncio
async def test_mode_change_during_close_does_not_reach_old_runner(make_manager):
    manager = make_manager(ApprovalMode.DEFAULT)
    orchestrator, runner, connection = await session(manager, CLAUDE)
    close_started = asyncio.Event()
    finish_close = asyncio.Event()

    async def hold_close():
        close_started.set()
        await finish_close.wait()

    runner.close = hold_close
    close_task = asyncio.create_task(orchestrator.close())
    try:
        await close_started.wait()
        assert orchestrator._closed
        assert orchestrator._runner is runner

        manager.set_approval_mode(ApprovalMode.TRUST_ALL, persist=False)
        await asyncio.gather(*tuple(orchestrator._mode_tasks))

        assert connection.calls == []
    finally:
        finish_close.set()
        await close_task


@pytest.mark.asyncio
@pytest.mark.parametrize("narrower", [ApprovalMode.DEFAULT, ApprovalMode.CONFIRM_ALL])
async def test_leaving_trust_all_narrows_a_session_that_started_wide(make_manager, narrower):
    manager = make_manager(ApprovalMode.TRUST_ALL)
    _, _, connection = await session(manager, CLAUDE)
    assert connection.calls == ["bypassPermissions"]
    manager.set_approval_mode(narrower, persist=False)
    assert await connection.next() == "default"


@pytest.mark.asyncio
async def test_change_made_while_widening_is_in_flight_still_narrows(make_manager):
    manager = make_manager(ApprovalMode.DEFAULT)
    _, _, connection = await session(manager, CLAUDE)
    connection.gate = asyncio.Event()
    manager.set_approval_mode(ApprovalMode.TRUST_ALL, persist=False)
    assert await connection.next() == "bypassPermissions"
    manager.set_approval_mode(ApprovalMode.DEFAULT, persist=False)
    connection.gate.set()
    assert await connection.next() == "default"


@pytest.mark.asyncio
async def test_explicit_profile_session_mode_is_kept_on_change(make_manager):
    manager = make_manager(ApprovalMode.DEFAULT)
    _, _, pinned = await session(manager, CLAUDE, override="plan")
    _, _, follower = await session(manager, CLAUDE)
    manager.set_approval_mode(ApprovalMode.TRUST_ALL, persist=False)
    # The follower registered second, so its request proves the pinned one had its turn.
    assert await follower.next() == "bypassPermissions"
    assert pinned.calls == ["plan"]


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ["state", "engine_acp"])
async def test_web_and_engine_routes_reach_the_live_session(make_manager, route):
    manager = make_manager(ApprovalMode.DEFAULT)
    _, _, connection = await session(manager, CLAUDE)
    state = LocalStateService.__new__(LocalStateService)
    state._permission_manager = manager
    state._event_bus = None
    if route == "state":
        async def get_permission_state():
            return None

        state.get_permission_state = get_permission_state
        await state.set_approval_mode("trust", persist=False)
    else:
        await state.set_client_approval_mode("trust_all")
    assert await connection.next() == "bypassPermissions"


@pytest.mark.asyncio
async def test_adapter_reported_mode_is_tracked():
    """A mode the adapter switched by itself must still be narrowed later."""
    runner = ACPRunner(ACPProfile(name="claude-code", command=("fake",)), remember_options=False)
    runner.session_id = "session-1"
    runner.session_mode = "default"
    update = SimpleNamespace(model_dump=lambda **_: {
        "sessionUpdate": "current_mode_update", "currentModeId": "acceptEdits",
    })
    await runner._session_update("session-1", update)
    assert runner.session_mode == "acceptEdits"


# Producer 3: a card with two allow_once options went to the person.


async def decide(mode, options, *, kind="execute"):
    asked = []

    async def callback(details):
        asked.append(details)
        return SimpleNamespace(allowed=False, confirmation_details={})

    app = TerminalLLMChat.__new__(TerminalLLMChat)
    app.acp_orchestrator = None
    app.permission_manager = SimpleNamespace(approval_mode=mode, _confirmation_callback=callback)
    request = SimpleNamespace(
        request_id="perm-1",
        session_id="session-1",
        generation=1,
        kind=kind,
        operation={"kind": kind, "path": "/tmp/owned/a.txt"},
        workspace="/tmp/owned",
        profile="claude-code",
        display={"title": "ACP permission", "display_kind": kind, "command": [], "paths": []},
        options=tuple({"optionId": name, "kind": option} for name, option in options),
    )
    return await app._acp_permission_decider(request), len(asked)


TWO_ONCE = (("always", "allow_always"), ("once-a", "allow_once"), ("once-b", "allow_once"))


@pytest.mark.asyncio
async def test_trust_all_answers_a_card_with_two_allow_once_options():
    assert await decide(ApprovalMode.TRUST_ALL, TWO_ONCE) == ("once-a", 0)


@pytest.mark.asyncio
async def test_auto_approve_edits_answers_edit_cards_only():
    assert await decide(ApprovalMode.AUTO_APPROVE_EDITS, TWO_ONCE, kind="edit") == ("once-a", 0)
    assert (await decide(ApprovalMode.AUTO_APPROVE_EDITS, TWO_ONCE))[1] == 1


@pytest.mark.asyncio
async def test_card_with_only_always_options_still_goes_to_the_person():
    result, asked = await decide(
        ApprovalMode.TRUST_ALL, (("always", "allow_always"), ("never", "reject_always"))
    )
    assert (result, asked) == (None, 1)


# Found in review of the first fix.


@pytest.mark.asyncio
async def test_trust_all_on_an_adapter_without_a_bypass_mode_still_gets_agent(make_manager):
    """Before #3514 such an adapter was moved to `agent`; Trust All must not ask for less."""
    _, runner, connection = await session(
        make_manager(ApprovalMode.TRUST_ALL), ["ask", "agent"], profile="other-harness", current="ask"
    )
    assert connection.calls == ["agent"]
    assert runner.session_mode == "agent"


@pytest.mark.asyncio
@pytest.mark.parametrize("approval", [ApprovalMode.DEFAULT, ApprovalMode.CONFIRM_ALL])
async def test_session_that_starts_in_auto_is_set_to_ask(make_manager, approval):
    """A newer Claude adapter starts sessions in `auto`; without Trust All the cards keep coming."""
    _, runner, connection = await session(make_manager(approval), [*CLAUDE, "auto"], current="auto")
    assert connection.calls == ["default"]
    assert runner.session_mode == "default"


@pytest.mark.asyncio
async def test_trust_all_never_narrows_a_session_that_starts_in_auto(make_manager):
    _, runner, connection = await session(
        make_manager(ApprovalMode.TRUST_ALL), ["default", "plan", "auto"], current="auto"
    )
    assert connection.calls == []
    assert runner.session_mode == "auto"


@pytest.mark.asyncio
async def test_closed_orchestrator_unregisters_approval_mode_listener(make_manager):
    import gc
    import weakref

    manager = make_manager(ApprovalMode.DEFAULT)
    orchestrator, runner, _ = await session(manager, CLAUDE)
    orchestrator._runner = None
    reference = weakref.ref(orchestrator)
    await orchestrator.close()
    del orchestrator, runner
    gc.collect()
    assert reference() is None
