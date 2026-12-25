"""Coalesce server tool-change signals outside the SDK receive path."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from mcp.types import ToolListChangedNotification

logger = logging.getLogger(__name__)


class MCPToolChangeNotifier:
    def __init__(self) -> None:
        self._tools_changed_handler: Callable[[], Awaitable[None]] | None = None
        self._tools_changed_task: asyncio.Task | None = None
        self._tools_changed_pending = False
        self._tools_changed_closed = False

    def set_tools_changed_handler(self, handler: Callable[[], Awaitable[None]]) -> None:
        self._tools_changed_handler = handler

    async def _mcp_message_handler(self, message: Any) -> None:
        if isinstance(message, ToolListChangedNotification):
            self._queue_tools_changed()

    def _queue_tools_changed(self) -> None:
        if self._tools_changed_closed or self._tools_changed_handler is None:
            return
        self._tools_changed_pending = True
        if self._tools_changed_task is None or self._tools_changed_task.done():
            self._tools_changed_task = asyncio.create_task(self._drain_tools_changed())

    async def _drain_tools_changed(self) -> None:
        while self._tools_changed_pending and not self._tools_changed_closed:
            self._tools_changed_pending = False
            try:
                assert self._tools_changed_handler is not None
                await self._tools_changed_handler()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning("Could not refresh changed MCP tools")

    def _stop_tools_changed(self) -> None:
        self._tools_changed_closed = True
        self._tools_changed_pending = False
        task = self._tools_changed_task
        if task is not None and not task.done() and task is not asyncio.current_task():
            task.cancel()
