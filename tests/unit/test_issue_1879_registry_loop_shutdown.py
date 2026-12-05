"""Late registry errors close even when the owning event loop shuts down (#1879)."""

import asyncio
import io
import threading
import urllib.error

import pytest

from kollabor.apps import registry


@pytest.mark.usefixtures("no_unclosed_resources")
def test_losing_hedged_error_closes_after_loop_shutdown(monkeypatch):
    monkeypatch.setattr(registry, "HEDGE_SECONDS", 0)
    registry.clear_cache()
    both_started = threading.Barrier(2)
    release = threading.Event()
    finished = threading.Event()

    class Body(io.BytesIO):
        def __init__(self):
            super().__init__(b"late error")
            self.closed_event = threading.Event()

        def close(self):
            super().close()
            self.closed_event.set()

    body = Body()
    error = urllib.error.HTTPError("https://registry.invalid", 503, "Busy", {}, body)
    calls = 0
    lock = threading.Lock()

    def get(path):
        nonlocal calls
        with lock:
            calls += 1
            call = calls
        both_started.wait()
        if call == 1:
            return {"servers": []}
        try:
            release.wait(5)
            raise error
        finally:
            finished.set()

    try:
        asyncio.run(registry._get_cached("/loop-close-hedged-error", get, tries=2))
        release.set()
        assert finished.wait(2), "losing request did not finish"
        assert body.closed_event.wait(2), "late losing HTTP error body stayed open after loop shutdown"
    finally:
        release.set()
        error.close()


@pytest.mark.usefixtures("no_unclosed_resources")
def test_late_plain_search_error_closes_after_loop_shutdown(monkeypatch):
    monkeypatch.setattr(registry, "PLAIN_GRACE_SECONDS", 0)
    registry.clear_cache()
    plain_started = threading.Event()
    release = threading.Event()
    finished = threading.Event()

    class Body(io.BytesIO):
        def __init__(self):
            super().__init__(b"late plain error")
            self.closed_event = threading.Event()

        def close(self):
            super().close()
            self.closed_event.set()

    body = Body()
    error = urllib.error.HTTPError("https://registry.invalid", 503, "Busy", {}, body)

    def get(path):
        if "search=xx%2F" in path or "search=%2Fxx" in path:
            return {"servers": []}
        plain_started.set()
        try:
            release.wait(5)
            raise error
        finally:
            finished.set()

    async def run():
        search_task = asyncio.create_task(registry.search("xx", get))
        assert await asyncio.to_thread(plain_started.wait, 2), "plain registry request did not start"
        await search_task

    try:
        asyncio.run(run())
        release.set()
        assert finished.wait(2), "plain registry request did not finish"
        assert body.closed_event.wait(2), "late plain HTTP error body stayed open after loop shutdown"
    finally:
        release.set()
        error.close()
