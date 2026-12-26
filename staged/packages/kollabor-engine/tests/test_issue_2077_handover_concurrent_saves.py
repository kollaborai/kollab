"""Concurrent off-loop session saves must preserve every handover record."""

import asyncio
import os
import threading
from types import SimpleNamespace

import pytest
from kollabor_engine import handover
from kollabor_engine.handover import HandoverStore
from kollabor_engine.hub_bridge import HubBridge


class _SnapshotBarrierList(list):
    def __init__(self, values, barrier):
        super().__init__(values)
        self._barrier = barrier
        self._reads = 0
        self._lock = threading.Lock()

    def __iter__(self):
        with self._lock:
            self._reads += 1
            synchronize = self._reads <= 2
        if synchronize:
            try:
                self._barrier.wait(timeout=0.2)
            except threading.BrokenBarrierError:
                pass
        return super().__iter__()


@pytest.mark.asyncio
async def test_concurrent_session_persistence_keeps_both_records(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(handover, "_process_started_at", lambda _pid: 1.0)
    monkeypatch.setattr(HubBridge, "get_agent_by_identity", lambda *_a, **_k: None)
    store = HandoverStore(38401, path=tmp_path / "handover.json")
    store.acquire()
    store._data["sessions"] = _SnapshotBarrierList(
        store._data["sessions"], threading.Barrier(2)
    )

    def make_session(name):
        daemon = SimpleNamespace(
            pid=os.getpid(),
            project=str(tmp_path),
            identity=name,
            agent_name=name,
            socket_path=name,
        )
        return SimpleNamespace(
            session_id=name,
            workspace=str(tmp_path),
            requested_identity=name,
            agent=name,
            profile=None,
            created_at=None,
            conversation_id=name,
            display_name=name,
            daemon=daemon,
        )

    await asyncio.gather(
        *(asyncio.to_thread(store.register_session, make_session(name)) for name in ("a", "b"))
    )

    assert {row["session_id"] for row in store._data["sessions"]} == {"a", "b"}
    store.close(graceful=False)
