"""ACP session modes follow approvals unless the profile opts in."""
import os
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor.llm.acp_bridge import ACPProfile, ACPRunner
from kollabor.llm.acp_orchestrator import ACPOrchestrator
from kollabor.llm.acp_state import ACPBinding
from kollabor_ai.profile_manager import LLMProfile
from kollabor_events.permissions_models import ApprovalMode


class Bus:
    def __init__(self, mode):
        self.manager = SimpleNamespace(approval_mode=mode)
        self.display = SimpleNamespace(display_system_message=MockMessage())

    def get_service(self, name):
        return {"permission_manager": self.manager,
                "llm_service": SimpleNamespace(message_display_service=self.display)}.get(name)


class MockMessage:
    def __init__(self):
        self.messages = []

    def __call__(self, message):
        self.messages.append(message)


def setup_runner(mode, *, profile="codex-cli", override=None, offered=None, current="agent"):
    bus = Bus(mode)
    orchestrator = ACPOrchestrator(bus)
    runner = ACPRunner(ACPProfile(name=profile, command=("fake",), session_mode=override), remember_options=False)
    runner.session_id = "session-1"
    runner._connection = SimpleNamespace(set_session_mode=AsyncMock())
    runner.session_modes = {"currentModeId": current, "availableModes": [
        {"id": name, "name": name} for name in (offered if offered is not None else
            ["read-only", "agent", "agent-full-access", "bypassPermissions"])
    ]}
    return orchestrator, runner, bus


@pytest.mark.asyncio
@pytest.mark.parametrize("approval,expected", [
    (ApprovalMode.CONFIRM_ALL, "read-only"),
    (ApprovalMode.DEFAULT, "agent"),
    (ApprovalMode.AUTO_APPROVE_EDITS, "agent"),
    (ApprovalMode.TRUST_ALL, "agent-full-access"),
])
async def test_approval_mode_maps_to_advertised_mode(approval, expected):
    orchestrator, runner, _ = setup_runner(approval, current="other")
    await orchestrator._apply_session_mode(runner)
    runner._connection.set_session_mode.assert_awaited_once_with(session_id="session-1", mode_id=expected)
    assert runner.session_mode == expected


@pytest.mark.asyncio
async def test_trust_all_selects_full_access_when_adapter_advertises_it():
    orchestrator, runner, _ = setup_runner(ApprovalMode.TRUST_ALL, current="agent")
    await orchestrator._apply_session_mode(runner)
    runner._connection.set_session_mode.assert_awaited_once_with(
        session_id="session-1", mode_id="agent-full-access"
    )
    assert runner.session_mode == "agent-full-access"


@pytest.mark.asyncio
async def test_selected_mode_is_shown_in_chat():
    orchestrator, runner, bus = setup_runner(ApprovalMode.CONFIRM_ALL, current="agent")
    await orchestrator._apply_session_mode(runner)
    messages = bus.display.display_system_message.messages
    assert len(messages) == 1
    assert "read-only" in messages[0]


@pytest.mark.asyncio
async def test_claude_normal_mode_preserves_user_default():
    orchestrator, runner, _ = setup_runner(ApprovalMode.TRUST_ALL, profile="claude-code", current="default")
    await orchestrator._apply_session_mode(runner)
    runner._connection.set_session_mode.assert_not_awaited()
    assert runner.session_mode == "default"


@pytest.mark.asyncio
async def test_override_is_explicit_and_round_trips():
    data = {"provider": "acp", "command": ["fake"], "session_mode": "agent-full-access"}
    profile = LLMProfile.from_dict("test", data)
    assert profile.to_dict()["session_mode"] == "agent-full-access"
    assert ACPProfile.from_dict("test", data).session_mode == "agent-full-access"
    orchestrator, runner, _ = setup_runner(ApprovalMode.CONFIRM_ALL, override=profile.session_mode)
    await orchestrator._apply_session_mode(runner)
    runner._connection.set_session_mode.assert_awaited_once_with(session_id="session-1", mode_id="agent-full-access")


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["missing", "error"])
async def test_unavailable_or_failed_mode_warns_once_and_keeps_current(failure, caplog):
    override = "missing" if failure == "missing" else "read-only"
    orchestrator, runner, bus = setup_runner(ApprovalMode.CONFIRM_ALL, override=override)
    if failure == "error":
        runner._connection.set_session_mode.side_effect = RuntimeError("refused")
    await orchestrator._apply_session_mode(runner)
    assert runner.session_mode == "agent"
    assert len(bus.display.display_system_message.messages) == 1
    assert "mode" in caplog.text.lower()


@pytest.mark.asyncio
@pytest.mark.parametrize("approval", list(ApprovalMode))
async def test_only_trust_all_selects_full_access(approval):
    orchestrator, runner, _ = setup_runner(approval, current="other")
    await orchestrator._apply_session_mode(runner)
    selected_modes = {
        call.kwargs["mode_id"] for call in runner._connection.set_session_mode.await_args_list
    }
    if approval == ApprovalMode.TRUST_ALL:
        assert selected_modes == {"agent-full-access"}
    else:
        for mode_id in selected_modes:
            assert mode_id not in {"agent-full-access", "bypassPermissions"}


MODE_ADAPTER = """
import asyncio
import acp
from acp.schema import (
    AgentCapabilities, InitializeResponse, LoadSessionResponse, NewSessionResponse,
    ResumeSessionResponse, SessionCapabilities, SessionMode, SessionModeState,
    SessionResumeCapabilities, SetSessionModeResponse,
)

LOG = __LOG__
MODES = SessionModeState(current_mode_id="agent", available_modes=[
    SessionMode(id=mode, name=mode) for mode in ("read-only", "agent", "agent-full-access")
])


def record(line):
    with open(LOG, "a", encoding="utf-8") as handle:
        handle.write(line + "\\n")


class Agent:
    def on_connect(self, conn):
        pass

    async def initialize(self, protocol_version, **kwargs):
        resume = SessionResumeCapabilities() if __RESUME__ else None
        return InitializeResponse(protocol_version=1, agent_capabilities=AgentCapabilities(
            load_session=True, session_capabilities=SessionCapabilities(resume=resume)))

    async def new_session(self, cwd, mcp_servers=None, **kwargs):
        record("new_session")
        return NewSessionResponse(session_id="fresh-1", modes=MODES)

    async def resume_session(self, session_id, cwd, mcp_servers=None, **kwargs):
        record(f"resume_session {session_id}")
        return ResumeSessionResponse(modes=MODES)

    async def load_session(self, session_id, cwd, mcp_servers=None, **kwargs):
        record(f"load_session {session_id}")
        return LoadSessionResponse(modes=MODES)

    async def set_session_mode(self, session_id, mode_id, **kwargs):
        record(f"set_session_mode {session_id} {mode_id}")
        return SetSessionModeResponse()


# session/resume is an unstable ACP method: the SDK refuses it unless the agent opts in.
asyncio.run(acp.run_agent(Agent(), use_unstable_protocol=True))
"""


@pytest.mark.asyncio
@pytest.mark.parametrize("branch", ["new", "resumed", "loaded"])
async def test_runner_start_applies_selected_mode_on_each_session_branch(tmp_path, branch):
    """ACPRunner.start runs the orchestrator's mode callback after new, resumed and loaded sessions."""
    log = tmp_path / "adapter.log"
    adapter = (MODE_ADAPTER.replace("__LOG__", repr(str(log)))
               .replace("__RESUME__", str(branch == "resumed")))
    command = (sys.executable, "-c", adapter)
    cwd = os.path.realpath(str(tmp_path))
    binding = None if branch == "new" else ACPBinding(
        session_id="saved-1", workspace=cwd, profile="codex-cli", command=command, capabilities={},
    )
    session_id, session_call = {
        "new": ("fresh-1", "new_session"),
        "resumed": ("saved-1", "resume_session saved-1"),
        "loaded": ("saved-1", "load_session saved-1"),
    }[branch]
    orchestrator = ACPOrchestrator(Bus(ApprovalMode.TRUST_ALL))
    runner = ACPRunner(
        ACPProfile(name="codex-cli", command=command, cwd=cwd),
        remember_options=False, persist_profile_resolution=False,
    )
    # The same assignment ACPOrchestrator._start_owned makes before it calls start().
    runner.session_mode_callback = orchestrator._apply_session_mode
    try:
        assert await runner.start(binding=binding) == session_id
        assert runner.session_mode == "agent-full-access"
    finally:
        await runner.close()
    assert log.read_text(encoding="utf-8").splitlines() == [
        session_call, f"set_session_mode {session_id} agent-full-access",
    ]
