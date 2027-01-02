"""Remote adapter installs run asynchronously and obey device edit policy."""

import asyncio
import threading

import pytest
from fastapi import HTTPException
from kollabor_engine import agent_settings_operations as operations
from kollabor_engine.routes import profiles


async def call(operation, data, *, trust=True):
    return await operations.run_operation(operation, data, workspace="", agent="koda", open_trust=trust)


async def finish_new_tasks(before):
    tasks = asyncio.all_tasks() - before - {asyncio.current_task()}
    await asyncio.gather(*tasks)


@pytest.mark.asyncio
async def test_start_deduplicates_and_finishes(monkeypatch):
    monkeypatch.setattr(operations, "remote_edits_allowed", lambda: True)
    started, release = threading.Event(), threading.Event()
    calls = []

    def install(adapter):
        calls.append(adapter)
        started.set()
        release.wait()
        return {"success": True, "message": "Adapter installed."}

    monkeypatch.setattr(profiles, "_run_acp_install", install)
    before = asyncio.all_tasks()
    try:
        result = await call("adapter_install", {"adapter": "codex-cli", "package": "wrong@1", "version": "0"})
        assert result["state"] == "installing"
        assert await asyncio.to_thread(started.wait, 5)
        assert (await call("adapter_install", {"adapter": "codex-cli"}))["state"] == "installing"
        assert calls == ["codex-cli"]
    finally:
        release.set()
        await finish_new_tasks(before)
    assert (await call("adapter_install_state", {"adapter": "codex-cli"}))["state"] == "done"


@pytest.mark.asyncio
async def test_failure_and_retry(monkeypatch):
    monkeypatch.setattr(operations, "remote_edits_allowed", lambda: True)
    calls = []

    def install(adapter):
        calls.append(adapter)
        return {"success": False, "message": "Install failed."} if len(calls) == 1 else {"success": True}

    monkeypatch.setattr(profiles, "_run_acp_install", install)
    before = asyncio.all_tasks()
    assert (await call("adapter_install", {"adapter": "claude-code"}))["state"] == "installing"
    await finish_new_tasks(before)
    assert await call("adapter_install_state", {"adapter": "claude-code"}) == {
        "state": "failed", "message": "Install failed."
    }
    before = asyncio.all_tasks()
    assert (await call("adapter_install", {"adapter": "claude-code"}))["state"] == "installing"
    await finish_new_tasks(before)
    assert (await call("adapter_install_state", {"adapter": "claude-code"}))["state"] == "done"
    assert calls == ["claude-code", "claude-code"]


@pytest.mark.asyncio
async def test_authorization_and_invalid_keys(monkeypatch):
    monkeypatch.setattr(operations, "remote_edits_allowed", lambda: False)
    calls = []
    monkeypatch.setattr(profiles, "_run_acp_install", lambda adapter: calls.append(adapter))
    with pytest.raises(HTTPException) as denied:
        await call("adapter_install", {"adapter": "codex-cli"})
    assert denied.value.status_code == 403
    monkeypatch.setattr(operations, "remote_edits_allowed", lambda: True)
    with pytest.raises(HTTPException) as denied:
        await call("adapter_install", {"adapter": "codex-cli"}, trust=False)
    assert denied.value.status_code == 403
    for operation in ("adapter_install", "adapter_install_state"):
        for adapter in ("unknown", "", None, []):
            with pytest.raises(HTTPException) as invalid:
                await call(operation, {"adapter": adapter})
            assert invalid.value.status_code == 400
    assert calls == []


@pytest.mark.asyncio
async def test_idle_and_unexpected_failure(monkeypatch):
    monkeypatch.setattr(operations, "remote_edits_allowed", lambda: True)
    monkeypatch.setattr(operations, "_adapter_install_states", {})
    assert await call("adapter_install_state", {"adapter": "codex-cli"}) == {"state": "idle", "message": ""}

    def install(adapter):
        raise RuntimeError("unexpected failure")

    monkeypatch.setattr(profiles, "_run_acp_install", install)
    before = asyncio.all_tasks()
    results = await asyncio.gather(*(call("adapter_install", {"adapter": "codex-cli"}) for _ in range(2)))
    assert [result["state"] for result in results] == ["installing", "installing"]
    await finish_new_tasks(before)
    result = await call("adapter_install_state", {"adapter": "codex-cli"})
    assert result["state"] == "failed"
    assert result["message"]
