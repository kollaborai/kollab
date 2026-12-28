import asyncio
import logging
from types import SimpleNamespace

import pytest
from acp.schema import PermissionOption, ToolCallStart

from kollabor.application import TerminalLLMChat
from kollabor.llm.acp_bridge import ACPPermissionBridge, ACPProfile, ACPRunner
from kollabor_agent.permissions.manager import ApprovalMode


@pytest.mark.asyncio
@pytest.mark.parametrize("path", [
    "grant", "auto:TRUST_ALL", "auto:AUTO_APPROVE_EDITS", "person", "timeout",
    "cancelled", "no-callback", "refused-malformed",
])
async def test_permission_log_paths(path, caplog, monkeypatch, tmp_path):
    started = asyncio.Event()

    async def callback(_details):
        started.set()
        if path in ("timeout", "cancelled"):
            await asyncio.Future()
        return SimpleNamespace(allowed=True, confirmation_details={})

    mode = {
        "auto:TRUST_ALL": ApprovalMode.TRUST_ALL,
        "auto:AUTO_APPROVE_EDITS": ApprovalMode.AUTO_APPROVE_EDITS,
    }.get(path, ApprovalMode.DEFAULT)
    app = TerminalLLMChat.__new__(TerminalLLMChat)
    app.acp_orchestrator = None
    app.permission_manager = SimpleNamespace(
        approval_mode=mode, _confirmation_callback=None if path == "no-callback" else callback,
        has_acp_grant=lambda *_: path == "grant",
    )
    bridge = ACPPermissionBridge(app._acp_permission_decider)
    runner = ACPRunner(ACPProfile("fake", ("fake",), cwd=str(tmp_path)), bridge)
    runner.session_id = "session"
    runner.generation = runner._active_generation = 1
    bridge.bind("session", 1)
    runner._schedule_permission_cancel = lambda *_: None
    options = [PermissionOption(optionId="yes", name="private command secret", kind="allow_once"),
               PermissionOption(optionId="no", name="private path /secret/file", kind="reject_once")]
    if path == "refused-malformed":
        options.append(options[0])
    tool = ToolCallStart(sessionUpdate="tool_call", toolCallId="card-1", title="private command secret",
                         kind="edit", locations=[{"path": str(tmp_path / "secret-file")}])
    if path == "timeout":
        async def immediate_timeout(tasks, **_kwargs):
            await started.wait()
            return set(), set(tasks)
        monkeypatch.setattr("kollabor.llm.acp_bridge.asyncio.wait", immediate_timeout)
    caplog.set_level(logging.INFO)
    pending = asyncio.create_task(runner._request_permission("session", tool, options))
    if path == "cancelled":
        await started.wait()
        bridge.cancel()
    response = await pending
    lines = [record.getMessage() for record in caplog.records if "ACP permission" in record.getMessage()]
    assert len(lines) == 2
    assert "card-1" in lines[0] and "fake" in lines[0] and "edit" in lines[0]
    assert "allow_once,reject_once" in lines[0] and mode.name in lines[0]
    assert "card-1" in lines[1] and f"path={path}" in lines[1] and "ms" in lines[1]
    expected = "reject_once" if path == "timeout" else (
        "allow_once" if path in ("grant", "auto:TRUST_ALL", "auto:AUTO_APPROVE_EDITS", "person") else "none"
    )
    assert f"option={expected}" in lines[1]
    assert response.outcome.outcome == ("selected" if expected != "none" else "cancelled")
    assert "private command secret" not in caplog.text
    assert "/secret/file" not in caplog.text
    assert str(tmp_path) not in caplog.text


@pytest.mark.asyncio
async def test_callback_exception_is_logged_as_cancelled(tmp_path, caplog):
    async def callback(_details):
        raise RuntimeError("confirmation failed")

    app = TerminalLLMChat.__new__(TerminalLLMChat)
    app.acp_orchestrator = None
    app.permission_manager = SimpleNamespace(
        approval_mode=ApprovalMode.DEFAULT,
        _confirmation_callback=callback,
        has_acp_grant=lambda *_: False,
    )
    bridge = ACPPermissionBridge(app._acp_permission_decider)
    runner = ACPRunner(ACPProfile("fake", ("fake",), cwd=str(tmp_path)), bridge)
    runner.session_id = "session"
    runner.generation = runner._active_generation = 1
    bridge.bind("session", 1)
    runner._schedule_permission_cancel = lambda *_: None
    caplog.set_level(logging.INFO)

    response = await runner._request_permission(
        "session",
        ToolCallStart(sessionUpdate="tool_call", toolCallId="card-1", title="edit", kind="edit"),
        [PermissionOption(optionId="yes", name="Allow", kind="allow_once")],
    )

    settled = next(
        record.getMessage()
        for record in caplog.records
        if "ACP permission settled" in record.getMessage()
    )
    assert "path=cancelled" in settled
    assert "option=none" in settled
    assert response.outcome.outcome == "cancelled"
