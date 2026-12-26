"""Track which session MCP entries changed during an attach attempt.

This is an in-memory observer, not a lock or a durable operation fence. Callers
must still serialize mutations and reject expired operations before acting.
"""

from __future__ import annotations

import asyncio
import math
import secrets
import threading
import time
import weakref
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator


@dataclass
class _Watch:
    names: frozenset[str]
    expires_at: float
    changed: set[str] = field(default_factory=set)


@dataclass
class _Scope:
    operation: str
    name: str
    thread: int
    task: weakref.ReferenceType[asyncio.Task[Any]] | None
    active: bool = True


def _current_task() -> asyncio.Task[Any] | None:
    try:
        return asyncio.current_task()
    except RuntimeError:
        return None


class MCPMutationTracker:
    """Bounded, agent-local watches for concurrent changes to named servers."""

    def __init__(self, *, now: Callable[[], float] = time.monotonic, limit: int = 32) -> None:
        self._now = now
        self._limit = limit
        self._lock = threading.RLock()
        self._watches: dict[str, _Watch] = {}
        self._scope: ContextVar[_Scope | None] = ContextVar("mcp_mutation_scope", default=None)

    def _expire(self) -> None:
        now = self._now()
        for operation, watch in list(self._watches.items()):
            if watch.expires_at <= now:
                del self._watches[operation]

    def begin(self, names: list[str], *, lifetime: float) -> str:
        if (not isinstance(names, list) or not names or len(names) > 128
                or any(not isinstance(name, str) or not name or len(name) > 64 for name in names)
                or len(set(names)) != len(names) or isinstance(lifetime, bool)
                or not isinstance(lifetime, (int, float)) or not math.isfinite(lifetime)
                or lifetime <= 0 or lifetime > 7200):
            raise ValueError("Invalid MCP attach watch")
        with self._lock:
            self._expire()
            if len(self._watches) >= self._limit:
                raise ValueError("Too many pending MCP attaches")
            operation = secrets.token_hex(32)
            if operation in self._watches:
                raise RuntimeError("MCP attach identifier is unavailable")
            self._watches[operation] = _Watch(frozenset(names), self._now() + lifetime)
            return operation

    def _watch(self, operation: str, name: str) -> _Watch:
        self._expire()
        watch = self._watches.get(operation)
        if watch is None or name not in watch.names:
            raise ValueError("MCP attach is no longer available")
        return watch

    def changed(self, operation: str, name: str) -> bool:
        with self._lock:
            return name in self._watch(operation, name).changed

    @contextmanager
    def own(self, operation: str, name: str) -> Iterator[None]:
        with self._lock:
            watch = self._watch(operation, name)
            if name in watch.changed:
                raise ValueError("MCP server changed during attach")
        task = _current_task()
        scope = _Scope(operation, name, threading.get_ident(), weakref.ref(task) if task is not None else None)
        token = self._scope.set(scope)
        try:
            yield
        finally:
            with self._lock:
                scope.active = False
            self._scope.reset(token)

    def mark(self, name: str) -> None:
        with self._lock:
            if not self._watches:
                return
            self._expire()
            scope = self._scope.get()
            thread = threading.get_ident()
            task = _current_task()
            for operation, watch in self._watches.items():
                if name not in watch.names:
                    continue
                if (scope is None or not scope.active or scope.operation != operation
                        or scope.name != name or scope.thread != thread
                        or (scope.task() if scope.task is not None else None) is not task):
                    watch.changed.add(name)

    def finish(self, operation: str) -> None:
        with self._lock:
            self._expire()
            if self._watches.pop(operation, None) is None:
                raise ValueError("MCP attach is no longer available")


class MCPTrackedDict(dict[str, Any]):
    """Notify an observer on each top-level assignment or removal."""

    def __init__(self, mark: Callable[[str], None]) -> None:
        super().__init__()
        self._mark = mark

    def __setitem__(self, key: str, value: Any) -> None:
        super().__setitem__(key, value)
        self._mark(key)

    def __delitem__(self, key: str) -> None:
        super().__delitem__(key)
        self._mark(key)

    def pop(self, key: str, *default: Any) -> Any:
        present = key in self
        result = super().pop(key, *default)
        if present:
            self._mark(key)
        return result

    def popitem(self) -> tuple[str, Any]:
        key, value = super().popitem()
        self._mark(key)
        return key, value

    def clear(self) -> None:
        names = list(self)
        super().clear()
        for name in names:
            self._mark(name)

    def update(self, *args: Any, **kwargs: Any) -> None:
        for key, value in dict(*args, **kwargs).items():
            self[key] = value

    def setdefault(self, key: str, default: Any = None) -> Any:
        if key not in self:
            self[key] = default
        return self[key]

    def __ior__(self, other: Any) -> MCPTrackedDict:
        self.update(other)
        return self
