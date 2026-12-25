"""Coalesce server tool-change signals outside the SDK receive path."""

import asyncio
import contextvars
import logging
import uuid
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack, asynccontextmanager, contextmanager
from typing import Any

from mcp import types as mcp_types
from mcp.client.subscriptions import PromptsListChanged, ResourcesListChanged, ResourceUpdated, ToolsListChanged
from mcp.shared.exceptions import MCPError
from mcp.types import (
    PromptListChangedNotification,
    ResourceListChangedNotification,
    ResourceUpdatedNotification,
    ToolListChangedNotification,
)

from .mcp_elicitation import _bounded_json, _safe_url

logger = logging.getLogger(__name__)
_elicitation_owner: contextvars.ContextVar[tuple[Any, asyncio.Task] | None] = contextvars.ContextVar(
    "mcp_elicitation_owner", default=None
)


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
        self._resource_lock = asyncio.Lock()
        self._resource_monitors: dict[str, bool] = {}
        self._resource_tasks: dict[str, asyncio.Task] = {}
        self._resource_monitor_unavailable = False
        self._resource_monitor_attempted = False
        self._legacy_resource_stream_observable = True
        self._elicitation_operations: dict[asyncio.Task, int] = {}
        self._interaction_deadlines: dict[asyncio.Task, list[dict[str, Any]]] = {}
        self._interaction_pauses: dict[asyncio.Task, int] = {}

    @asynccontextmanager
    async def _interaction_timeout(self, seconds: float):
        """Enforce a network deadline with at most two minutes for user input."""
        task = asyncio.current_task()
        if task is None:
            raise RuntimeError("MCP interaction has no owning operation")
        async with self._timeout_factory(seconds) as timer:
            entry = {"timer": timer, "ceiling": None, "remaining": None}
            if isinstance(timer, asyncio.Timeout) and timer.when() is not None:
                entry["ceiling"] = timer.when() + 120
            self._interaction_deadlines.setdefault(task, []).append(entry)
            try:
                yield timer
            finally:
                deadlines = self._interaction_deadlines[task]
                deadlines.remove(entry)
                if not deadlines:
                    self._interaction_deadlines.pop(task, None)

    @contextmanager
    def _pause_interaction_timeouts(self, task: asyncio.Task):
        count = self._interaction_pauses.get(task, 0)
        self._interaction_pauses[task] = count + 1
        if count == 0:
            now = asyncio.get_running_loop().time()
            for entry in self._interaction_deadlines.get(task, []):
                timer = entry["timer"]
                if isinstance(timer, asyncio.Timeout) and timer.when() is not None and not timer.expired():
                    entry["remaining"] = max(0.0, timer.when() - now)
                    timer.reschedule(entry["ceiling"])
        try:
            yield
        finally:
            remaining_count = self._interaction_pauses[task] - 1
            if remaining_count:
                self._interaction_pauses[task] = remaining_count
            else:
                self._interaction_pauses.pop(task, None)
                now = asyncio.get_running_loop().time()
                for entry in self._interaction_deadlines.get(task, []):
                    timer, remaining = entry["timer"], entry["remaining"]
                    if isinstance(timer, asyncio.Timeout) and remaining is not None and not timer.expired():
                        timer.reschedule(min(entry["ceiling"], now + remaining))
                        entry["remaining"] = None

    def set_elicitation_callback(self, callback: Any) -> None:
        if getattr(self, "_task", None) is not None:
            raise RuntimeError("MCP interaction handler must be set before connecting")
        self._elicitation_callback = callback

    @contextmanager
    def _elicitation_operation(self):
        task = asyncio.current_task()
        if task is None:
            raise RuntimeError("MCP interaction has no owning operation")
        self._elicitation_operations[task] = self._elicitation_operations.get(task, 0) + 1
        token = _elicitation_owner.set((self, task))
        try:
            yield
        finally:
            _elicitation_owner.reset(token)
            remaining = self._elicitation_operations[task] - 1
            if remaining:
                self._elicitation_operations[task] = remaining
            else:
                self._elicitation_operations.pop(task, None)

    def _elicitation_operation_owner(self) -> asyncio.Task | None:
        context = _elicitation_owner.get()
        if context:
            if context[0] is self and context[1] in self._elicitation_operations and not context[1].done():
                return context[1]
            return None
        live = [task for task in self._elicitation_operations if not task.done()]
        return live[0] if len(live) == 1 else None

    async def _offer_required_url_interactions(self, error: MCPError) -> dict[str, str]:
        """Offer legacy URL requirements; never replay the original operation."""
        invalid = {"error": "The MCP server requested an unsupported external interaction."}
        callback = getattr(self, "_elicitation_callback", None)
        data = error.data
        requests = data.get("elicitations") if isinstance(data, dict) else None
        if not callable(callback) or not isinstance(requests, list) or not 0 < len(requests) <= 16:
            return invalid
        try:
            _bounded_json(data, 65536)
        except ValueError:
            return invalid
        parsed = []
        seen = set()
        for raw in requests:
            if not isinstance(raw, dict) or raw.get("mode") != "url":
                return invalid
            identifier = raw.get("elicitationId")
            if not isinstance(identifier, str) or not identifier or len(identifier) > 256 or identifier in seen:
                return invalid
            seen.add(identifier)
            try:
                params = mcp_types.ElicitRequestURLParams.model_validate(raw)
                if len(params.message) > 4096:
                    return invalid
                _safe_url(params.url)
                parsed.append(params)
            except Exception:
                return invalid
        for params in parsed:
            result = await callback(None, params)
            if not isinstance(result, mcp_types.ElicitResult) or result.action != "accept":
                return {"error": "The external interaction was declined or canceled. "
                                 "Retry only if you want to continue."}
        return {"error": "Complete the external interaction, then ask to retry this MCP request."}

    @property
    def resource_notifications_available(self) -> bool | None:
        if not self._resource_monitor_attempted:
            return None
        return not self._resource_monitor_unavailable and all(self._resource_monitors.values())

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
            elif isinstance(message, (ResourceListChangedNotification, PromptListChangedNotification,
                                      ResourceUpdatedNotification)):
                self._invalidate_content()

    async def _subscribe_resource_changes(self, client: Any, uri: str, timeout: float) -> None:
        """Monitor an explicitly read resource, with a bounded per-server set."""
        self._resource_monitor_attempted = True
        session = getattr(client, "session", None)
        resources = getattr(getattr(session, "server_capabilities", None), "resources", None)
        if not getattr(resources, "subscribe", False):
            self._resource_monitor_unavailable = True
            return
        async with self._resource_lock:
            if self._tools_changed_closed or uri in self._resource_monitors:
                return
            if len(self._resource_monitors) >= 64:
                self._resource_monitor_unavailable = True
                return
            self._resource_monitors[uri] = False
            if self.protocol_version != "2026-07-28":
                if not self._legacy_resource_stream_observable:
                    self._resource_monitor_unavailable = True
                try:
                    async with asyncio.timeout(timeout):
                        await client.subscribe_resource(uri)
                    self._resource_monitors[uri] = True
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.warning("MCP resource updates are unavailable")
                return
            ready = asyncio.get_running_loop().create_future()
            task = asyncio.create_task(self._watch_resource_changes(client, uri, timeout, ready))
            self._resource_tasks[uri] = task
            try:
                async with asyncio.timeout(timeout):
                    await asyncio.shield(ready)
            except TimeoutError:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    async def _watch_resource_changes(self, client: Any, uri: str, timeout: float, ready: asyncio.Future) -> None:
        started = False
        retries = 0
        try:
            while not self._tools_changed_closed:
                if started:
                    if retries >= 3:
                        break
                    await self._subscription_retry_wait((1, 2, 4)[retries])
                    retries += 1
                try:
                    async with AsyncExitStack() as stack:
                        async with self._subscription_timeout_factory(timeout):
                            subscription = await stack.enter_async_context(client.listen(resource_subscriptions=[uri]))
                        if uri not in (getattr(subscription.honored, "resource_subscriptions", None) or ()):
                            if not started:
                                break
                            continue
                        self._resource_monitors[uri] = True
                        if not started:
                            started = True
                            ready.set_result(True)
                        else:
                            self._invalidate_content()
                        async for event in subscription:
                            if isinstance(event, ResourceUpdated):
                                retries = 0
                                self._invalidate_content()
                except asyncio.CancelledError:
                    raise
                except Exception:
                    if not started:
                        break
                    logger.warning("MCP resource update subscription ended")
                if not started or self._tools_changed_closed:
                    break
                self._resource_monitors[uri] = False
                self._invalidate_content()
        except asyncio.CancelledError:
            raise
        except Exception:
            if not self._tools_changed_closed:
                logger.warning("MCP resource update recovery failed")
        finally:
            if not ready.done():
                ready.set_result(False)
            if not self._tools_changed_closed:
                self._resource_monitors[uri] = False

    async def _close_resource_subscriptions(self) -> None:
        tasks = list(self._resource_tasks.values())
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._resource_tasks.clear()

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
