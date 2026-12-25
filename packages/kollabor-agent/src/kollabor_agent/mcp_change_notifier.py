"""Coalesce server tool-change signals outside the SDK receive path."""

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack
from typing import Any

from mcp.client.subscriptions import PromptsListChanged, ResourcesListChanged, ToolsListChanged
from mcp.types import PromptListChangedNotification, ResourceListChangedNotification, ToolListChangedNotification

logger = logging.getLogger(__name__)


class MCPToolChangeNotifier:
    def __init__(self) -> None:
        self._tools_changed_handler: Callable[[], Awaitable[None]] | None = None
        self._tools_changed_task: asyncio.Task | None = None
        self._tools_changed_pending = False
        self._tools_changed_closed = False
        self._tools_subscription_task: asyncio.Task | None = None
        self._tools_subscription_paused_handler: Callable[[], Awaitable[bool]] | None = None
        self._tools_subscription_lost_handler: Callable[[], Awaitable[None]] | None = None
        self._tools_subscription_lost_task: asyncio.Task | None = None
        self._subscription_retry_wait = asyncio.sleep
        self._subscription_retry_timeout = 30.0
        self._subscription_timeout_factory = asyncio.timeout
        self.change_notifications_available: bool | None = None
        self.content_notifications_available: bool | None = None
        self.tool_notifications_required = False
        self._content_epoch = uuid.uuid4().hex
        self._content_version = 0
        self._subscription_filter: dict[str, bool] = {}

    @property
    def content_revision(self) -> str:
        return f"{self._content_epoch}:{self._content_version}"

    def _invalidate_content(self) -> None:
        self._content_version += 1

    def set_tools_changed_handler(self, handler: Callable[[], Awaitable[None]]) -> None:
        self._tools_changed_handler = handler

    def set_tools_subscription_lost_handler(self, handler: Callable[[], Awaitable[None]]) -> None:
        self._tools_subscription_lost_handler = handler

    def set_tools_subscription_paused_handler(self, handler: Callable[[], Awaitable[bool]]) -> None:
        self._tools_subscription_paused_handler = handler

    async def _mcp_message_handler(self, message: Any) -> None:
        if self.protocol_version != "2026-07-28":
            if isinstance(message, ToolListChangedNotification):
                self._queue_tools_changed()
            elif isinstance(message, (ResourceListChangedNotification, PromptListChangedNotification)):
                self._invalidate_content()

    async def _start_tools_subscription(self, client: Any, timeout: float) -> None:
        capabilities = client.session.server_capabilities
        self._subscription_filter = {
            "tools_list_changed": bool(getattr(getattr(capabilities, "tools", None), "list_changed", False)),
            "resources_list_changed": bool(getattr(getattr(capabilities, "resources", None), "list_changed", False)),
            "prompts_list_changed": bool(getattr(getattr(capabilities, "prompts", None), "list_changed", False)),
        }
        self.tool_notifications_required = self._subscription_filter["tools_list_changed"]
        if (
            self._tools_changed_handler is None
            or client.session.protocol_version != "2026-07-28"
            or not any(self._subscription_filter.values())
        ):
            return
        ready = asyncio.get_running_loop().create_future()
        self._subscription_retry_timeout = timeout
        self._tools_subscription_task = asyncio.create_task(self._listen_for_tool_changes(client, ready))
        try:
            async with asyncio.timeout(timeout):
                acknowledged = await asyncio.shield(ready)
                self.change_notifications_available = (
                    acknowledged
                    and self.change_notifications_available is True
                    and not self._tools_subscription_task.done()
                )
        except TimeoutError:
            self.change_notifications_available = False
            if (
                self._subscription_filter.get("resources_list_changed")
                or self._subscription_filter.get("prompts_list_changed")
            ):
                self.content_notifications_available = False
            self._tools_subscription_task.cancel()
            await asyncio.gather(self._tools_subscription_task, return_exceptions=True)
            logger.warning("MCP tool change subscription could not start")

    async def _listen_for_tool_changes(self, client: Any, ready: asyncio.Future) -> None:
        started = False
        retries = 0
        try:
            while not self._tools_changed_closed:
                if started:
                    if retries >= 3:
                        break
                    await self._subscription_retry_wait((1, 2, 4)[retries])
                    retries += 1
                opened_at = asyncio.get_running_loop().time()
                try:
                    async with AsyncExitStack() as stack:
                        async with self._subscription_timeout_factory(self._subscription_retry_timeout):
                            subscription = await stack.enter_async_context(client.listen(**self._subscription_filter))
                        honored = (
                            not self.tool_notifications_required
                            or bool(getattr(subscription.honored, "tools_list_changed", False))
                        )
                        self.content_notifications_available = all(
                            not requested or bool(getattr(subscription.honored, name, False))
                            for name, requested in self._subscription_filter.items()
                            if name != "tools_list_changed"
                        )
                        if not honored:
                            if not ready.done():
                                ready.set_result(False)
                                return
                            continue
                        self.change_notifications_available = True
                        if not ready.done():
                            started = True
                            ready.set_result(True)
                        else:
                            self._invalidate_content()
                            if self.tool_notifications_required:
                                self._queue_tools_changed()
                        async for event in subscription:
                            if isinstance(event, ToolsListChanged):
                                retries = 0
                                self._queue_tools_changed()
                            elif isinstance(event, (ResourcesListChanged, PromptsListChanged)):
                                retries = 0
                                self._invalidate_content()
                except asyncio.CancelledError:
                    raise
                except Exception:
                    if not started:
                        break
                    logger.warning("MCP tool change subscription ended")
                if not started or self._tools_changed_closed:
                    break
                if asyncio.get_running_loop().time() - opened_at >= 30:
                    retries = 0
                self.change_notifications_available = False
                if (
                    self._subscription_filter.get("resources_list_changed")
                    or self._subscription_filter.get("prompts_list_changed")
                ):
                    self.content_notifications_available = False
                self._invalidate_content()
                pause = self._tools_subscription_paused_handler
                if pause is None or not await pause():
                    break
        except asyncio.CancelledError:
            raise
        except Exception:
            if not self._tools_changed_closed:
                self.change_notifications_available = False
                logger.warning("MCP tool change recovery failed")
        finally:
            if not started and (
                self._subscription_filter.get("resources_list_changed")
                or self._subscription_filter.get("prompts_list_changed")
            ):
                self.content_notifications_available = False
            if not ready.done():
                ready.set_result(False)
            elif not self._tools_changed_closed:
                self.change_notifications_available = False
                if self._tools_subscription_lost_handler is not None:
                    self._tools_subscription_lost_task = asyncio.create_task(
                        self._tools_subscription_lost_handler()
                    )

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
        subscription = self._tools_subscription_task
        if subscription is not None and not subscription.done() and subscription is not asyncio.current_task():
            subscription.cancel()
