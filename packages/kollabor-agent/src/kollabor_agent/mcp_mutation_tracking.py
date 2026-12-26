"""Track which session MCP entries changed during an attach attempt.

This is an in-memory observer, not a lock or a durable operation fence. Callers
must still serialize mutations and reject expired operations before acting.
"""

from __future__ import annotations

import asyncio
import copy
import math
import secrets
import threading
import time
import weakref
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import wraps
from typing import Any, Callable, Iterator


@dataclass
class _Watch:
    names: frozenset[str]
    expires_at: float
    ordered_names: tuple[str, ...] = ()
    data: Any = None
    preserve_expired: bool = False
    owners: int = 0
    changed: set[str] = field(default_factory=set)


@dataclass(frozen=True)
class _Receipt:
    expires_at: float
    status: str
    conflicts: tuple[str, ...] = ()
    ordered_names: tuple[str, ...] = ()


@dataclass(frozen=True)
class _Reservation:
    expires_at: float
    ordered_names: tuple[str, ...]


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
        self._receipts: dict[str, _Receipt] = {}
        self._reservations: dict[str, _Reservation] = {}
        self._receipt_limit = 1024
        self._receipt_lifetime = 7200.0
        self._scope: ContextVar[_Scope | None] = ContextVar("mcp_mutation_scope", default=None)

    def _expire(self) -> None:
        now = self._now()
        for operation, watch in list(self._watches.items()):
            if watch.expires_at <= now and not watch.preserve_expired:
                del self._watches[operation]
        for operation, receipt in list(self._receipts.items()):
            if receipt.expires_at <= now:
                del self._receipts[operation]
        for operation, reservation in list(self._reservations.items()):
            if reservation.expires_at <= now:
                del self._reservations[operation]

    @staticmethod
    def _valid_names(names: Any) -> bool:
        return (isinstance(names, list) and bool(names) and len(names) <= 128
                and all(isinstance(name, str) and name and len(name) <= 64 for name in names)
                and len(set(names)) == len(names))

    @staticmethod
    def _valid_operation(operation: Any) -> bool:
        return (isinstance(operation, str) and len(operation) == 64
                and all(char in "0123456789abcdef" for char in operation))

    def _new_identifier(self) -> str:
        operation = secrets.token_hex(32)
        if operation in self._watches or operation in self._receipts or operation in self._reservations:
            raise RuntimeError("MCP attach identifier is unavailable")
        return operation

    def _check_capacity(self, *, preserve_expired: bool) -> None:
        if len(self._watches) + len(self._reservations) >= self._limit:
            raise ValueError("Too many pending MCP attaches")
        if preserve_expired and (
            len(self._receipts) + len(self._reservations)
            + sum(watch.preserve_expired for watch in self._watches.values()) >= self._receipt_limit
        ):
            raise ValueError("Too many MCP attach outcomes awaiting expiry")

    def begin(self, names: list[str], *, lifetime: float, data: Any = None, preserve_expired: bool = False) -> str:
        if (not self._valid_names(names) or isinstance(lifetime, bool)
                or not isinstance(lifetime, (int, float)) or lifetime <= 0 or lifetime > 7200
                or not math.isfinite(lifetime) or not isinstance(preserve_expired, bool)):
            raise ValueError("Invalid MCP attach watch")
        with self._lock:
            self._expire()
            self._check_capacity(preserve_expired=preserve_expired)
            operation = self._new_identifier()
            self._watches[operation] = _Watch(
                frozenset(names), self._now() + lifetime, ordered_names=tuple(names),
                data=data, preserve_expired=preserve_expired,
            )
            return operation

    def reserve(self, names: list[str]) -> str:
        """Allocate a short-lived token without taking a state snapshot."""
        if not self._valid_names(names):
            raise ValueError("Invalid MCP server names")
        with self._lock:
            self._expire()
            self._check_capacity(preserve_expired=True)
            operation = self._new_identifier()
            self._reservations[operation] = _Reservation(self._now() + 120.0, tuple(names))
            return operation

    def reservation_state(self, operation: str, names: list[str]) -> str:
        if not self._valid_names(names) or not self._valid_operation(operation):
            raise ValueError("Invalid MCP server names or attach identifier")
        with self._lock:
            self._expire()
            reservation = self._reservations.get(operation)
            watch = self._watches.get(operation)
            receipt = self._receipts.get(operation)
            item = reservation or watch or receipt
            if item is None:
                raise ValueError("MCP attach is no longer available")
            if item.ordered_names != tuple(names):
                raise ValueError("MCP attach server names changed")
            if reservation is not None:
                return "reserved"
            if watch is not None:
                if watch.expires_at <= self._now():
                    raise ValueError("MCP attach is no longer available")
                return "pending"
            return "completed"

    def activate_reservation(self, operation: str, names: list[str], *, data: Any) -> None:
        with self._lock:
            if self.reservation_state(operation, names) != "reserved":
                raise ValueError("MCP attach is already active")
            self._watches[operation] = _Watch(
                frozenset(names), self._now() + 7200.0, ordered_names=tuple(names),
                data=data, preserve_expired=True,
            )
            del self._reservations[operation]

    def cancel_reservation(self, operation: str) -> None:
        """Fence a reserved token without touching any server state."""
        with self._lock:
            self._expire()
            reservation = self._reservations.get(operation) if self._valid_operation(operation) else None
            if reservation is None:
                raise ValueError("MCP attach is no longer available")
            self._receipts[operation] = _Receipt(
                self._now() + self._receipt_lifetime, "rolled_back", (), reservation.ordered_names,
            )
            del self._reservations[operation]

    def data(self, operation: str) -> Any:
        with self._lock:
            self._expire()
            watch = self._watches.get(operation) if isinstance(operation, str) else None
            if watch is None or watch.expires_at <= self._now():
                raise ValueError("MCP attach is no longer available")
            return watch.data

    def remaining(self, operation: str) -> float:
        with self._lock:
            self._expire()
            watch = self._watches.get(operation) if isinstance(operation, str) else None
            if watch is None:
                raise ValueError("MCP attach is no longer available")
            return max(0.0, watch.expires_at - self._now())

    def _watch(self, operation: str, name: str) -> _Watch:
        self._expire()
        watch = self._watches.get(operation)
        if watch is None or watch.expires_at <= self._now() or name not in watch.names:
            raise ValueError("MCP attach is no longer available")
        return watch

    def changed(self, operation: str, name: str) -> bool:
        with self._lock:
            return name in self._watch(operation, name).changed

    def assert_publication_allowed(self, name: str) -> None:
        """Reject publication when this task's attach no longer owns the server."""
        with self._lock:
            scope = self._scope.get()
            if scope is None or scope.name != name:
                return
            task = _current_task()
            if (not scope.active or scope.thread != threading.get_ident()
                    or (scope.task() if scope.task is not None else None) is not task):
                raise ValueError("MCP attach is no longer available")
            if name in self._watch(scope.operation, name).changed:
                raise ValueError("MCP server changed during attach")

    @contextmanager
    def publication(self, name: str) -> Iterator[None]:
        """Keep the ownership check and synchronous publication indivisible."""
        with self._lock:
            self.assert_publication_allowed(name)
            yield

    @contextmanager
    def own(self, operation: str, name: str) -> Iterator[None]:
        with self._lock:
            watch = self._watch(operation, name)
            if name in watch.changed:
                raise ValueError("MCP server changed during attach")
            watch.owners += 1
        with self._owner_scope(operation, name, watch):
            yield

    @contextmanager
    def _owner_scope(self, operation: str, name: str, watch: _Watch) -> Iterator[None]:
        task = _current_task()
        scope = _Scope(operation, name, threading.get_ident(), weakref.ref(task) if task is not None else None)
        token = self._scope.set(scope)
        try:
            yield
        finally:
            with self._lock:
                scope.active = False
                watch.owners -= 1
            self._scope.reset(token)

    def _expired_watch(self, operation: str, name: str | None = None) -> _Watch:
        self._expire()
        watch = self._watches.get(operation) if isinstance(operation, str) else None
        if (watch is None or not watch.preserve_expired or watch.expires_at > self._now()
                or (name is not None and name not in watch.names)):
            raise ValueError("Expired MCP attach is unavailable")
        return watch

    def expired_operations(self) -> list[str]:
        with self._lock:
            self._expire()
            now = self._now()
            return [operation for operation, watch in self._watches.items()
                    if watch.preserve_expired and watch.expires_at <= now]

    def expired_data(self, operation: str) -> Any:
        with self._lock:
            return self._expired_watch(operation).data

    def changed_expired(self, operation: str, name: str) -> bool:
        with self._lock:
            return name in self._expired_watch(operation, name).changed

    @contextmanager
    def own_expired(self, operation: str, name: str) -> Iterator[None]:
        with self._lock:
            watch = self._expired_watch(operation, name)
            if name in watch.changed or watch.owners:
                raise ValueError("Expired MCP attach cannot own this server")
            watch.owners += 1
        with self._owner_scope(operation, name, watch):
            yield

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

    def status(self, operation: str) -> dict[str, Any]:
        """Return bounded outcome evidence without exposing captured settings."""
        with self._lock:
            self._expire()
            if not self._valid_operation(operation):
                return {"status": "unknown"}
            receipt = self._receipts.get(operation)
            if receipt is not None:
                result: dict[str, Any] = {"status": receipt.status}
                if receipt.status in {"rolled_back", "expired"}:
                    result["conflicts"] = list(receipt.conflicts)
                return result
            watch = self._watches.get(operation)
            if watch is None:
                if operation in self._reservations:
                    return {"status": "reserved"}
                return {"status": "unknown"}
            return {"status": "cleanup_pending" if watch.expires_at <= self._now() else "pending"}

    def _remember(self, operation: str, watch: _Watch, outcome: str, conflicts: tuple[str, ...]) -> None:
        if (not watch.preserve_expired or outcome not in {"confirmed", "rolled_back", "expired"}
                or any(not isinstance(name, str) or name not in watch.names for name in conflicts)
                or len(set(conflicts)) != len(conflicts)
                or (outcome == "confirmed" and conflicts)):
            raise ValueError("Invalid MCP attach outcome")
        # Each preserved watch reserves a receipt slot at creation, so finishing
        # it cannot evict an unexpired outcome or fail for lack of capacity.
        self._receipts[operation] = _Receipt(
            self._now() + self._receipt_lifetime, outcome, conflicts, watch.ordered_names,
        )

    def finish(
        self, operation: str, *, outcome: str | None = None, conflicts: tuple[str, ...] = (),
    ) -> None:
        with self._lock:
            self._expire()
            watch = self._watches.get(operation) if isinstance(operation, str) else None
            if watch is None or watch.expires_at <= self._now() or watch.owners:
                raise ValueError("MCP attach is no longer available")
            if outcome is not None:
                self._remember(operation, watch, outcome, conflicts)
            del self._watches[operation]

    def finish_expired(
        self, operation: str, *, outcome: str | None = None, conflicts: tuple[str, ...] = (),
    ) -> None:
        with self._lock:
            watch = self._expired_watch(operation)
            if watch.owners:
                raise ValueError("Expired MCP attach is still active")
            if outcome is not None:
                self._remember(operation, watch, outcome, conflicts)
            del self._watches[operation]


def _locked_mutation(method: Callable[..., Any]) -> Callable[..., Any]:
    @wraps(method)
    def wrapped(self: Any, *args: Any, **kwargs: Any) -> Any:
        with self._mutation_lock:
            return method(self, *args, **kwargs)
    return wrapped


class MCPTrackedDict(dict[str, Any]):
    """Notify an observer on each top-level assignment or removal."""

    def __init__(self, mark: Callable[[str], None], *, lock: Any = None) -> None:
        super().__init__()
        self._mark = mark
        tracker = getattr(mark, "__self__", None)
        self._mutation_lock = (lock if lock is not None else tracker._lock
                               if isinstance(tracker, MCPMutationTracker) else threading.RLock())

    def __copy__(self) -> dict[str, Any]:
        return dict(self)

    def __deepcopy__(self, memo: dict[int, Any]) -> dict[str, Any]:
        snapshot: dict[str, Any] = {}
        memo[id(self)] = snapshot
        for key, value in self.items():
            snapshot[copy.deepcopy(key, memo)] = copy.deepcopy(value, memo)
        return snapshot

    @_locked_mutation
    def __setitem__(self, key: str, value: Any) -> None:
        super().__setitem__(key, value)
        self._mark(key)

    @_locked_mutation
    def __delitem__(self, key: str) -> None:
        super().__delitem__(key)
        self._mark(key)

    @_locked_mutation
    def pop(self, key: str, *default: Any) -> Any:
        present = key in self
        result = super().pop(key, *default)
        if present:
            self._mark(key)
        return result

    @_locked_mutation
    def popitem(self) -> tuple[str, Any]:
        key, value = super().popitem()
        self._mark(key)
        return key, value

    @_locked_mutation
    def clear(self) -> None:
        names = list(self)
        super().clear()
        for name in names:
            self._mark(name)

    @_locked_mutation
    def update(self, *args: Any, **kwargs: Any) -> None:
        for key, value in dict(*args, **kwargs).items():
            self[key] = value

    @_locked_mutation
    def setdefault(self, key: str, default: Any = None) -> Any:
        if key not in self:
            self[key] = default
        return self[key]

    @_locked_mutation
    def __ior__(self, other: Any) -> MCPTrackedDict:
        self.update(other)
        return self


def _tracked_value(value: Any, mark: Callable[[], None], memo: dict[int, Any], lock: Any) -> Any:
    """Copy JSON-like containers while attaching their parent change observer."""
    if isinstance(value, dict):
        if id(value) in memo:
            return memo[id(value)]
        result = _TrackedValueDict(mark, lock)
        memo[id(value)] = result
        for key, item in value.items():
            dict.__setitem__(result, key, _tracked_value(item, mark, memo, lock))
        return result
    if isinstance(value, list):
        if id(value) in memo:
            return memo[id(value)]
        result = _TrackedValueList(mark, lock)
        memo[id(value)] = result
        for item in value:
            list.append(result, _tracked_value(item, mark, memo, lock))
        return result
    return value


class _TrackedValueDict(MCPTrackedDict):
    def __init__(self, mark: Callable[[], None], lock: Any) -> None:
        self._value_mark = mark
        super().__init__(lambda _key: mark(), lock=lock)

    @_locked_mutation
    def __setitem__(self, key: str, value: Any) -> None:
        super().__setitem__(key, _tracked_value(value, self._value_mark, {}, self._mutation_lock))


class _TrackedValueList(list[Any]):
    def __init__(self, mark: Callable[[], None], lock: Any) -> None:
        super().__init__()
        self._mark = mark
        self._mutation_lock = lock

    def __copy__(self) -> list[Any]:
        return list(self)

    def __deepcopy__(self, memo: dict[int, Any]) -> list[Any]:
        snapshot: list[Any] = []
        memo[id(self)] = snapshot
        snapshot.extend(copy.deepcopy(value, memo) for value in self)
        return snapshot

    @_locked_mutation
    def __setitem__(self, key: Any, value: Any) -> None:
        memo: dict[int, Any] = {}
        wrapped = ([_tracked_value(item, self._mark, memo, self._mutation_lock) for item in value]
                   if isinstance(key, slice) else _tracked_value(value, self._mark, memo, self._mutation_lock))
        super().__setitem__(key, wrapped)
        self._mark()

    @_locked_mutation
    def __delitem__(self, key: Any) -> None:
        super().__delitem__(key)
        self._mark()

    @_locked_mutation
    def append(self, value: Any) -> None:
        super().append(_tracked_value(value, self._mark, {}, self._mutation_lock))
        self._mark()

    @_locked_mutation
    def extend(self, values: Any) -> None:
        memo: dict[int, Any] = {}
        wrapped = [_tracked_value(value, self._mark, memo, self._mutation_lock) for value in values]
        super().extend(wrapped)
        if wrapped:
            self._mark()

    @_locked_mutation
    def insert(self, index: int, value: Any) -> None:
        super().insert(index, _tracked_value(value, self._mark, {}, self._mutation_lock))
        self._mark()

    @_locked_mutation
    def pop(self, index: int = -1) -> Any:
        value = super().pop(index)
        self._mark()
        return value

    @_locked_mutation
    def remove(self, value: Any) -> None:
        super().remove(value)
        self._mark()

    @_locked_mutation
    def clear(self) -> None:
        if self:
            super().clear()
            self._mark()

    @_locked_mutation
    def reverse(self) -> None:
        super().reverse()
        self._mark()

    @_locked_mutation
    def sort(self, *args: Any, **kwargs: Any) -> None:
        try:
            super().sort(*args, **kwargs)
        finally:
            # A failed comparison can still leave the list reordered.
            self._mark()

    @_locked_mutation
    def __iadd__(self, values: Any) -> _TrackedValueList:
        self.extend(values)
        return self

    @_locked_mutation
    def __imul__(self, count: int) -> _TrackedValueList:
        super().__imul__(count)
        self._mark()
        return self


class MCPTrackedSettings(MCPTrackedDict):
    """Track assignments and nested dict/list changes to session settings."""

    def __init__(self, mark: Callable[[str], None]) -> None:
        super().__init__(mark)
        self._owners: dict[str, object] = {}

    @_locked_mutation
    def __setitem__(self, key: str, value: Any) -> None:
        owner = object()

        def changed() -> None:
            if self._owners.get(key) is owner:
                self._mark(key)

        wrapped = _tracked_value(value, changed, {}, self._mutation_lock)
        self._owners[key] = owner
        super().__setitem__(key, wrapped)

    @_locked_mutation
    def __delitem__(self, key: str) -> None:
        super().__delitem__(key)
        self._owners.pop(key, None)

    @_locked_mutation
    def pop(self, key: str, *default: Any) -> Any:
        value = super().pop(key, *default)
        self._owners.pop(key, None)
        return value

    @_locked_mutation
    def popitem(self) -> tuple[str, Any]:
        key, value = super().popitem()
        self._owners.pop(key, None)
        return key, value

    @_locked_mutation
    def clear(self) -> None:
        super().clear()
        self._owners.clear()
