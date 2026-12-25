"""A late plain-search error closes after registry.search stops waiting (#1879)."""

import asyncio
import io
import threading
import urllib.error

from kollabor.apps import registry


def test_late_plain_search_http_error_closes(monkeypatch):
    monkeypatch.setattr(registry, "PLAIN_GRACE_SECONDS", 0)
    registry.clear_cache()
    started = threading.Event()
    release = threading.Event()
    body = io.BytesIO(b"late registry error")
    error = urllib.error.HTTPError("https://registry.invalid", 503, "Busy", {}, body)

    def get(path):
        if "search=xx%2F" in path or "search=%2Fxx" in path:
            return {"servers": []}
        started.set()
        release.wait(2)
        raise error

    async def run():
        search_task = asyncio.create_task(registry.search("xx", get))
        assert await asyncio.to_thread(started.wait, 2), "plain registry request did not start"
        await search_task
        late_plain_tasks = tuple(registry._finishing)
        release.set()
        if late_plain_tasks:
            await asyncio.gather(*late_plain_tasks, return_exceptions=True)
        assert body.closed, "late plain-search HTTPError body remained open"

    try:
        asyncio.run(run())
    finally:
        release.set()


def test_cancelled_search_closes_late_plain_http_error():
    registry.clear_cache()
    narrow_ready = threading.Event()
    narrow_barrier = threading.Barrier(2)
    narrow_release = threading.Event()
    narrow_finished = threading.Event()
    narrow_lock = threading.Lock()
    narrow_finished_count = 0
    plain_started = threading.Event()
    plain_release = threading.Event()
    plain_finished = threading.Event()

    class TrackedBody(io.BytesIO):
        def __init__(self):
            super().__init__(b"late registry error")
            self.closed_event = threading.Event()

        def close(self):
            super().close()
            self.closed_event.set()

    body = TrackedBody()
    error = urllib.error.HTTPError("https://registry.invalid", 503, "Busy", {}, body)

    def get(path):
        nonlocal narrow_finished_count
        if "search=xx%2F" in path or "search=%2Fxx" in path:
            try:
                narrow_barrier.wait(5)
                narrow_ready.set()
                if not narrow_release.wait(5):
                    raise TimeoutError("narrow registry request was not released")
                return {"servers": []}
            finally:
                with narrow_lock:
                    narrow_finished_count += 1
                    if narrow_finished_count == 2:
                        narrow_finished.set()
        plain_started.set()
        try:
            if not plain_release.wait(5):
                raise TimeoutError("plain registry request was not released")
            raise error
        finally:
            plain_finished.set()

    async def run():
        search_task = asyncio.create_task(registry.search("xx", get))
        assert await asyncio.to_thread(narrow_ready.wait, 5), "both narrow registry requests did not start"
        assert await asyncio.to_thread(plain_started.wait, 5), "plain registry request did not start"
        search_task.cancel()
        try:
            await search_task
        except asyncio.CancelledError:
            pass
        else:
            raise AssertionError("cancelled registry search returned normally")

        late_plain_tasks = tuple(registry._finishing)
        narrow_release.set()
        plain_release.set()
        assert await asyncio.to_thread(narrow_finished.wait, 5), "narrow registry requests did not finish"
        assert await asyncio.to_thread(plain_finished.wait, 5), "plain registry request did not finish"
        if late_plain_tasks:
            await asyncio.gather(*late_plain_tasks, return_exceptions=True)
        assert await asyncio.to_thread(body.closed_event.wait, 5), "late plain-search HTTPError body remained open"
        assert body.closed

    try:
        asyncio.run(run())
    finally:
        narrow_release.set()
        plain_release.set()
