"""ACP session modes follow approvals unless the profile opts in."""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor.llm.acp_bridge import ACPProfile, ACPRunner
from kollabor.llm.acp_orchestrator import ACPOrchestrator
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
