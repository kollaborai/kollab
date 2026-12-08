"""The ACP warm discovery test waiter tolerates a busy test runner."""

import asyncio

import pytest
from test_acp_discovery import _until


@pytest.mark.asyncio
async def test_until_waits_for_warm_discovery_delayed_by_test_load():
    ready = asyncio.Event()
    loop = asyncio.get_running_loop()
    callback = loop.call_later(5.1, ready.set)

    try:
        await _until(ready.is_set)
    finally:
        callback.cancel()
