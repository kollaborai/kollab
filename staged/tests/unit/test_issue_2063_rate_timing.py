"""Exercise rate admission timing with a full live table."""

import time

import pytest

from plugins.hub.relay_backend import ENROLLMENT_MAX_RATE_SOURCES, InMemoryBackend, RelayLimits


@pytest.mark.asyncio
async def test_full_rate_table_admission_cost_is_bounded(monkeypatch):
    monkeypatch.setattr(time, "monotonic", lambda: 100.0)
    small = InMemoryBackend("node", RelayLimits())
    full = InMemoryBackend("node", RelayLimits())
    await small.consume_enrollment_rate("0", limit=1, window_ms=60_000)
    for i in range(ENROLLMENT_MAX_RATE_SOURCES):
        await full.consume_enrollment_rate(str(i), limit=1, window_ms=60_000)

    async def elapsed(backend):
        start = time.perf_counter()
        for _ in range(1000):
            assert not await backend.consume_enrollment_rate("0", limit=1, window_ms=60_000)
        return time.perf_counter() - start

    baseline = await elapsed(small)
    at_capacity = await elapsed(full)
    assert at_capacity < max(0.1, baseline * 50)
