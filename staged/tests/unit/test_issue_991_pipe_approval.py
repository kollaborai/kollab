"""Pipe approval mode is process-local and never waits for a prompt (#991)."""

import asyncio
from types import SimpleNamespace

import pytest

from kollabor.application import TerminalLLMChat
from kollabor.cli import parse_arguments
from kollabor_agent.permissions import PermissionManager, RiskAssessor
from kollabor_events.permissions_models import ApprovalMode, RiskAssessmentRules


class _EventBus:
    async def emit_with_hooks(self, *_args, **_kwargs):
        return None

    def get_service(self, _name):
        return None


class _ConfigService:
    def __init__(self):
        self.saved = []

    def get(self, _key, default=None):
        return default

    def save_key(self, *args):
        self.saved.append(args)


def _manager(mode, config_service=None):
    config = {"kollabor": {"permissions": {"enabled": True, "approval_mode": mode}}}
    return PermissionManager(
        config=config,
        risk_assessor=RiskAssessor(RiskAssessmentRules(), config),
        event_bus=_EventBus(),
        config_service=config_service,
    )


@pytest.mark.parametrize(
    "mode",
    ["confirm_all", "default", "auto_approve_edits", "trust_all"],
)
def test_pipe_cli_accepts_each_approval_mode(mode):
    args = parse_arguments(argv=["-p", "--approval", mode])

    assert args.pipe is True
    assert args.approval == mode
    assert args._unknown_args == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("mode", "tool", "allowed"),
    [
        ("confirm_all", {"type": "terminal", "command": "echo ok"}, False),
        ("default", {"type": "terminal", "command": "echo ok"}, True),
        ("default", {"type": "unknown_tool", "name": "unknown_tool"}, False),
        ("auto_approve_edits", {"type": "file_edit", "file": "a.txt"}, True),
        ("auto_approve_edits", {"type": "terminal", "command": "echo ok"}, False),
        ("trust_all", {"type": "terminal", "command": "echo ok"}, True),
    ],
)
async def test_pipe_approval_modes_apply_without_waiting(mode, tool, allowed):
    manager = _manager(mode)
    manager.pipe_mode = True

    async def prompt(_details):
        raise AssertionError("pipe mode must not open a confirmation prompt")

    manager.set_confirmation_callback(prompt)
    decision = await asyncio.wait_for(manager.check_permission(tool), timeout=0.1)

    assert decision.allowed is allowed
    if not allowed:
        assert "needs approval" in decision.reason.lower()


@pytest.mark.asyncio
async def test_start_pipe_mode_applies_mode_without_saving_config():
    app = TerminalLLMChat.__new__(TerminalLLMChat)
    app.args = SimpleNamespace(approval="confirm_all", json=False)
    config_service = _ConfigService()
    app.permission_manager = _manager("trust_all", config_service)
    app.renderer = SimpleNamespace(pipe_mode=False)
    app._start_plugin_supervisor = lambda: None
    app._load_config_hooks = _noop
    app._initialize_llm_core = _inspect_pipe_settings(app)
    app._cleanup_or_raise = _noop

    with pytest.raises(RuntimeError, match="startup stopped after inspection"):
        await app.start_pipe_mode("hello")

    assert app.permission_manager.approval_mode is ApprovalMode.CONFIRM_ALL
    assert config_service.saved == []


async def _noop():
    return None


def _inspect_pipe_settings(app):
    async def initialize():
        assert app.permission_manager.pipe_mode is True
        assert app.permission_manager.approval_mode is ApprovalMode.CONFIRM_ALL
        raise RuntimeError("startup stopped after inspection")

    return initialize
