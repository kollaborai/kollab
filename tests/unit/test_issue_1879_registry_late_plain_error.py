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
