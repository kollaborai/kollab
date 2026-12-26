"""Tracked MCP writes and their change records must be one atomic operation."""

import asyncio
import threading
from unittest.mock import AsyncMock

import pytest

from kollabor_agent.mcp_integration import MCPIntegration
from kollabor_agent.mcp_mutation_tracking import MCPMutationTracker, MCPTrackedDict, MCPTrackedSettings


class ObservedLock:
    def __init__(self):
        self.lock = threading.RLock()
        self.attempted = threading.Event()
        self.owner_thread = threading.get_ident()
        self.depth = 0

    def __enter__(self):
        if threading.get_ident() != self.owner_thread:
            self.attempted.set()
        self.lock.acquire()
        self.depth += 1
        return self

    def __exit__(self, *_args):
        self.depth -= 1
        self.lock.release()


@pytest.mark.parametrize("kind", ["settings", "nested_dict", "nested_list", "connection"])
def test_write_cannot_be_seen_before_its_change_record(kind):
    tracker = MCPMutationTracker()
    lock = tracker._lock = ObservedLock()
    settings = MCPTrackedSettings(tracker.mark)
    connections = MCPTrackedDict(tracker.mark)
    settings["server"] = {"nested": {"enabled": True}, "items": [1]}
    operation = tracker.begin(["server"], lifetime=30)

    def change():
        if kind == "settings":
            settings["server"] = {"enabled": False}
        elif kind == "nested_dict":
            settings["server"]["nested"]["enabled"] = False
        elif kind == "nested_list":
            settings["server"]["items"].append(2)
        else:
            connections["server"] = object()

    worker = threading.Thread(target=change)
    with lock:
        worker.start()
        lock.attempted.wait()
        # The writer is waiting on the tracker lock. Its value and its change
        # record must still describe the same state until the lock is released.
        observed = (dict(settings["server"]["nested"]), list(settings["server"]["items"])) if kind in (
            "nested_dict", "nested_list"
        ) else ("server" in connections if kind == "connection" else "nested" in settings["server"])
        changed = tracker.changed(operation, "server")
    worker.join()

    assert not changed
    assert observed == (({"enabled": True}, [1]) if kind in ("nested_dict", "nested_list")
                        else False if kind == "connection" else True)
    assert tracker.changed(operation, "server")


@pytest.mark.asyncio
async def test_publication_keeps_ownership_check_and_writes_atomic(monkeypatch, tmp_path):
    monkeypatch.setattr(MCPIntegration, "_load_mcp_config", lambda _self: None)
    integration = MCPIntegration(workspace=tmp_path)
    tracker = integration._mcp_mutations = MCPMutationTracker()
    lock = tracker._lock = ObservedLock()
    integration.session_servers = MCPTrackedSettings(tracker.mark)
    integration.server_connections = MCPTrackedDict(tracker.mark)
    operation = tracker.begin(["server"], lifetime=30)

    class Connection:
        initialized = True
        close = AsyncMock()

    connection = Connection()
    integration._active_connections.add(connection)
    original_check = tracker.assert_publication_allowed
    worker = threading.Thread(target=lambda: integration.session_servers.__setitem__("server", {"enabled": False}))

    def competing_write(name):
        original_check(name)
        assert lock.depth > 0, "publication released the tracker lock after checking ownership"
        worker.start()
        lock.attempted.wait()
        assert "server" not in integration.session_servers

    monkeypatch.setattr(tracker, "assert_publication_allowed", competing_write)
    try:
        with tracker.own(operation, "server"):
            await integration._publish_mcp_tools(
                "server", "https://fixture.invalid/mcp", connection,
                [{"name": "probe", "inputSchema": {"type": "object"}}],
                integration._connection_generation, True,
            )
    finally:
        if worker.ident is not None:
            await asyncio.to_thread(worker.join)

    assert tracker.changed(operation, "server")
    assert integration.session_servers["server"]["enabled"] is False
    await integration.shutdown()
