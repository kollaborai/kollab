"""The permission helper must consume DaemonPool.adopt's reuse result."""

import asyncio
import importlib.util
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest


@pytest.mark.asyncio
async def test_permission_helper_uses_adopted_handle(monkeypatch):
    helper_path = (
        Path(__file__).resolve().parents[3]
        / "tests/tmux/lib/answer_prompt_elsewhere.py"
    )
    spec = importlib.util.spec_from_file_location(
        "answer_prompt_elsewhere", helper_path
    )
    assert spec is not None and spec.loader is not None
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)

    events = asyncio.Queue()
    events.put_nowait(
        {"type": "permission_request", "tool_id": "tool", "permission_id": "p"}
    )
    cancel = AsyncMock()
    handle = SimpleNamespace(
        subscribe=lambda: events,
        state=SimpleNamespace(cancel_current_request=cancel),
    )

    class Bridge:
        def discover_sessions(self, *, use_cache=False):
            return [{"session_id": "s"}]

    class Pool:
        async def adopt(self, *args, **kwargs):
            return handle, False

        async def stop(self, session_id):
            return None

    monkeypatch.setattr(helper, "HubBridge", Bridge)
    monkeypatch.setattr(helper, "DaemonPool", Pool)

    await helper.main("STOP")

    cancel.assert_awaited_once_with()
