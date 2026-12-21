"""A successful hedged registry call closes concurrent losing HTTP errors (#1879)."""

import asyncio
import io
import threading
import urllib.error

from kollabor.apps import registry


def test_success_closes_concurrent_losing_http_error(monkeypatch):
    monkeypatch.setattr(registry, "HEDGE_SECONDS", 0)
    for attempt in range(20):
        registry.clear_cache()
        both_started = threading.Barrier(2)
        lock = threading.Lock()
        calls = 0
        body = io.BytesIO(b"error")
        error = urllib.error.HTTPError("https://registry.invalid", 503, "Busy", {}, body)

        def get(path):
            nonlocal calls
            with lock:
                calls += 1
                call = calls
            both_started.wait()
            if call == 1:
                return {"servers": []}
            raise error

        asyncio.run(registry._get_cached(f"/race-{attempt}", get, tries=2))
        assert body.closed, f"attempt {attempt}: losing HTTP error body remained open"
