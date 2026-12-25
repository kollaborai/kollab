"""Device- and session-bound lifecycle for remote MCP authorization attempts."""

import asyncio
import hashlib
import logging
import re
import secrets
import time
from dataclasses import dataclass, field
from typing import Any, Callable
from urllib.parse import parse_qs, urlsplit

from kollabor_agent.mcp_oauth import InvalidRemoteMCPCallback, validate_remote_callback_uri
from kollabor_rpc import RpcMethodNotFound

from .mcp_callback_mailbox_client import CallbackMailboxClient
from .session_context import SessionReadContext

logger = logging.getLogger(__name__)

# Allow one bounded daemon/arm/mailbox cleanup pass after the attempt expires.
_CLEANUP_SECRET_GRACE = 100.0


class RemoteMCPCallbackMismatch(ValueError):
    """The agent did not confirm the callback selected by the local engine."""


@dataclass(eq=False, slots=True)
class _Attempt:
    attempt_id: str
    session_id: str
    session: Any
    server: str
    owner: SessionReadContext
    state: str = field(repr=False)
    expires: float
    timer: asyncio.TimerHandle | None = None
    exchange: asyncio.Task | None = None
    mailbox_secret: str | None = field(default=None, repr=False)
    scrub_timer: asyncio.TimerHandle | None = field(default=None, repr=False)
    mailbox_arming: asyncio.Task | None = field(default=None, repr=False)
    mailbox_lock: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)
    cleanup_lock: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)
    daemon_cleaned: bool = False
    mailbox_cleaned: bool = False


class RemoteMCPAuthorizationBroker:
    """Bind a daemon attempt to a verified phone context and one live agent."""

    def __init__(
        self,
        callback_uri: str,
        get_session: Callable[[str], Any],
        *,
        clock: Callable[[], float] = time.monotonic,
        ttl: float = 300,
        limit: int = 128,
        mailbox: CallbackMailboxClient | None = None,
    ):
        self.callback_uri = validate_remote_callback_uri(callback_uri)
        if ttl <= 0 or limit <= 0:
            raise ValueError("Invalid remote MCP authorization limits")
        self._get_session = get_session
        self._clock = clock
        self._ttl = ttl
        self._limit = limit
        self._mailbox = mailbox
        self._starting = 0
        self._start_done: set[asyncio.Event] = set()
        self._attempts: dict[str, _Attempt] = {}
        self._discarding: set[str] = set()
        # Includes daemon-only cleanup when no mailbox is configured.
        self._mailbox_cleanup: dict[str, _Attempt] = {}
        self._cleanup_retrying: set[str] = set()
        self._cleanup_tasks: set[asyncio.Task] = set()
        self._closed = False

    @property
    def mailbox_enabled(self) -> bool:
        return self._mailbox is not None

    def _track(self, task: asyncio.Task) -> None:
        self._cleanup_tasks.add(task)

        def finished(done: asyncio.Task) -> None:
            self._cleanup_tasks.discard(done)
            if not done.cancelled():
                try:
                    done.result()
                except Exception:
                    logger.warning("Remote MCP authorization cleanup failed")

        task.add_done_callback(finished)

    @staticmethod
    def _owner_valid(owner: Any) -> bool:
        return isinstance(owner, SessionReadContext) and not owner.revoked

    @staticmethod
    def _challenge(result: Any, callback_uri: str) -> tuple[str, str, str]:
        if not isinstance(result, dict):
            raise ValueError("Invalid remote MCP authorization")
        attempt_id, url = result.get("attempt_id"), result.get("authorization_url")
        if (
            not isinstance(attempt_id, str)
            or not re.fullmatch(r"[A-Za-z0-9_-]{20,128}", attempt_id)
            or not isinstance(url, str)
            or not url
            or len(url) > 16384
            or any(ord(char) <= 32 or ord(char) >= 127 for char in url)
        ):
            raise ValueError("Invalid remote MCP authorization")
        try:
            parsed = urlsplit(url)
            _ = parsed.port
            values = parse_qs(parsed.query, keep_blank_values=True, max_num_fields=128)
            states = values.get("state", [])
            if (
                parsed.scheme != "https"
                or not parsed.hostname
                or "@" in parsed.netloc
                or parsed.fragment
                or result.get("callback_uri") != callback_uri
                or values.get("redirect_uri") != [callback_uri]
                or len(states) != 1
                or not states[0]
                or not states[0].isascii()
                or len(states[0]) > 8192
            ):
                raise ValueError
        except ValueError:
            raise ValueError("Invalid remote MCP authorization") from None
        return attempt_id, url, states[0]

    async def _abandon_result(
        self, session_id: str, session: Any, server: str, owner: SessionReadContext, result: Any,
    ) -> None:
        attempt_id = result.get("attempt_id") if isinstance(result, dict) else None
        if (
            isinstance(attempt_id, str)
            and 0 < len(attempt_id) <= 128
            and attempt_id not in self._attempts
            and attempt_id not in self._discarding
        ):
            pending = _Attempt(
                attempt_id, session_id, session, server, owner, "", self._clock() + self._ttl,
                mailbox_cleaned=True,
            )
            self._discarding.add(attempt_id)
            self._mailbox_cleanup[attempt_id] = pending
            await self._abandon(pending)

    async def _abandon_result_safely(
        self, session_id: str, session: Any, server: str, owner: SessionReadContext, result: Any,
    ) -> None:
        task = asyncio.create_task(self._abandon_result(session_id, session, server, owner, result))
        self._track(task)
        await asyncio.shield(task)

    def _release_start(self, done: asyncio.Event) -> None:
        if done in self._start_done:
            self._start_done.discard(done)
            self._starting -= 1
            done.set()

    async def _cleanup_start(
        self, task: asyncio.Task, session_id: str, session: Any, server: str,
        owner: SessionReadContext, done: asyncio.Event,
    ) -> None:
        try:
            async with asyncio.timeout(110):
                result = await task
                await self._abandon_result(session_id, session, server, owner, result)
        except Exception:
            logger.warning("Remote MCP authorization startup cleanup failed")
        finally:
            self._release_start(done)

    async def _cleanup_mailbox_start(self, attempt: _Attempt, done: asyncio.Event) -> None:
        try:
            await self._abandon(attempt)
        except Exception:
            logger.warning("Remote MCP authorization startup cleanup failed")
        finally:
            self._release_start(done)

    async def start(self, session_id: str, server: str, owner: SessionReadContext) -> dict[str, Any]:
        if self._closed or not self._owner_valid(owner):
            raise ValueError("Remote MCP authorization is unavailable")
        session = self._get_session(session_id)
        if session is None:
            raise ValueError("Remote MCP authorization is unavailable")
        for pending in tuple(self._mailbox_cleanup.values()):
            if pending.session_id == session_id and pending.server == server:
                if pending.cleanup_lock.locked() or pending.attempt_id in self._cleanup_retrying:
                    raise ValueError("Remote MCP authorization cleanup is incomplete")
                self._cleanup_retrying.add(pending.attempt_id)
                cleanup = asyncio.create_task(self._abandon(pending))
                self._track(cleanup)
                cleanup.add_done_callback(
                    lambda _task, attempt_id=pending.attempt_id: self._cleanup_retrying.discard(attempt_id)
                )
                try:
                    await asyncio.shield(cleanup)
                except Exception:
                    raise ValueError("Remote MCP authorization cleanup is incomplete") from None
        if (self._closed or not self._owner_valid(owner) or self._get_session(session_id) is not session
                or len(self._attempts) + len(self._discarding) + self._starting >= self._limit):
            raise ValueError("Remote MCP authorization is unavailable")
        self._starting += 1
        start_done = asyncio.Event()
        self._start_done.add(start_done)
        cleanup_owns_reservation = False
        try:
            try:
                async with asyncio.timeout(45):
                    async with session._mcp_lock:
                        task = asyncio.create_task(
                            session.state.begin_remote_mcp_authorization(server, self.callback_uri)
                        )
                        try:
                            result = await asyncio.shield(task)
                        except asyncio.CancelledError:
                            cleanup = asyncio.create_task(
                                self._cleanup_start(task, session_id, session, server, owner, start_done)
                            )
                            self._track(cleanup)
                            cleanup_owns_reservation = True
                            raise
            except RpcMethodNotFound:
                raise RemoteMCPCallbackMismatch("Invalid remote MCP authorization") from None
            except TimeoutError:
                raise ValueError("Remote MCP authorization could not start") from None
            candidate = result.get("attempt_id") if isinstance(result, dict) else None
            if isinstance(candidate, str) and (candidate in self._attempts or candidate in self._discarding):
                raise ValueError("Invalid remote MCP authorization")
            if self._closed or not self._owner_valid(owner) or self._get_session(session_id) is not session:
                await self._abandon_result_safely(session_id, session, server, owner, result)
                raise ValueError("Remote MCP authorization is unavailable")
            if (isinstance(result, dict) and result.get("status") in ("connected", "authorization_required")
                    and result.get("callback_uri") != self.callback_uri):
                await self._abandon_result_safely(session_id, session, server, owner, result)
                raise RemoteMCPCallbackMismatch("Invalid remote MCP authorization")
            if isinstance(result, dict) and result.get("status") == "connected":
                return {"status": "connected"}
            try:
                attempt_id, url, state = self._challenge(result, self.callback_uri)
                if result.get("status") != "authorization_required" or attempt_id in self._attempts:
                    raise ValueError
            except Exception:
                await self._abandon_result_safely(session_id, session, server, owner, result)
                raise ValueError("Invalid remote MCP authorization") from None
            attempt = _Attempt(attempt_id, session_id, session, server, owner, state, self._clock() + self._ttl)
            self._attempts[attempt_id] = attempt
            loop = asyncio.get_running_loop()
            attempt.timer = loop.call_later(self._ttl, self._expire, attempt)
            if self._mailbox is not None:
                attempt.mailbox_secret = secrets.token_urlsafe(32)
                arm = asyncio.create_task(self._mailbox.arm(state, attempt.mailbox_secret))
                attempt.mailbox_arming = arm
                try:
                    await asyncio.shield(arm)
                except asyncio.CancelledError:
                    cleanup = asyncio.create_task(self._cleanup_mailbox_start(attempt, start_done))
                    self._track(cleanup)
                    cleanup_owns_reservation = True
                    raise
                except Exception:
                    await self._abandon_safely(attempt)
                    raise ValueError("Remote MCP authorization could not start") from None
                if (
                    self._closed or not self._owner_valid(owner)
                    or self._get_session(session_id) is not session
                    or self._attempts.get(attempt_id) is not attempt
                    or self._clock() >= attempt.expires
                ):
                    await self._abandon_safely(attempt)
                    raise ValueError("Remote MCP authorization is unavailable")
            return {
                "status": "authorization_required",
                "attempt_id": attempt_id,
                "authorization_url": url,
                "callback_uri": self.callback_uri,
            }
        finally:
            if not cleanup_owns_reservation:
                self._release_start(start_done)

    def _remove(self, attempt: _Attempt) -> bool:
        if self._attempts.get(attempt.attempt_id) is not attempt:
            return False
        self._attempts.pop(attempt.attempt_id)
        if attempt.timer is not None:
            attempt.timer.cancel()
        return True

    async def _abandon(self, attempt: _Attempt) -> None:
        if self._mailbox is not None:
            await self._abandon_mailbox(attempt)
            return
        if self._remove(attempt):
            self._discarding.add(attempt.attempt_id)
            self._mailbox_cleanup[attempt.attempt_id] = attempt
            attempt.state = ""
            if attempt.exchange is not None and not attempt.exchange.done():
                attempt.exchange.cancel()
        elif self._mailbox_cleanup.get(attempt.attempt_id) is not attempt:
            return
        async with attempt.cleanup_lock:
            if self._mailbox_cleanup.get(attempt.attempt_id) is not attempt:
                return
            try:
                async with asyncio.timeout(65):
                    await attempt.session.state.abandon_mcp_authorization_start(attempt.server, attempt.attempt_id)
            except asyncio.CancelledError:
                task = asyncio.current_task()
                if task is not None and task.cancelling():
                    raise
                raise ValueError("Remote MCP authorization cleanup is incomplete") from None
            except Exception:
                raise ValueError("Remote MCP authorization cleanup is incomplete") from None
            self._mailbox_cleanup.pop(attempt.attempt_id, None)
            self._discarding.discard(attempt.attempt_id)

    async def _abandon_mailbox(self, attempt: _Attempt) -> None:
        assert self._mailbox is not None
        if self._remove(attempt):
            self._discarding.add(attempt.attempt_id)
            self._mailbox_cleanup[attempt.attempt_id] = attempt
            delay = max(0.0, attempt.expires + _CLEANUP_SECRET_GRACE - self._clock())
            attempt.scrub_timer = asyncio.get_running_loop().call_later(delay, self._scrub_mailbox_secret, attempt)
            if attempt.exchange is not None and not attempt.exchange.done():
                attempt.exchange.cancel()
        elif self._mailbox_cleanup.get(attempt.attempt_id) is not attempt:
            return
        async with attempt.cleanup_lock:
            if self._mailbox_cleanup.get(attempt.attempt_id) is not attempt:
                return
            failed = False
            if not attempt.daemon_cleaned:
                try:
                    async with asyncio.timeout(65):
                        await attempt.session.state.abandon_mcp_authorization_start(attempt.server, attempt.attempt_id)
                    attempt.daemon_cleaned = True
                except asyncio.CancelledError:
                    task = asyncio.current_task()
                    if task is not None and task.cancelling():
                        raise
                    failed = True
                except Exception:
                    failed = True
            if not attempt.mailbox_cleaned:
                arm = attempt.mailbox_arming
                arm_done = arm is None or arm.cancelled()
                if arm is not None and not arm_done:
                    try:
                        async with asyncio.timeout(15):
                            await asyncio.shield(arm)
                        arm_done = True
                    except asyncio.CancelledError:
                        if not arm.cancelled():
                            raise
                        arm_done = True
                    except TimeoutError:
                        failed = True
                    except Exception:
                        arm_done = True
                if arm_done:
                    try:
                        async with asyncio.timeout(15):
                            if attempt.mailbox_secret is None:
                                digest = hashlib.sha256(attempt.state.encode("ascii")).hexdigest()
                                await self._mailbox.abandon_digest(digest)
                            else:
                                await self._mailbox.cancel(attempt.state, attempt.mailbox_secret)
                        attempt.mailbox_cleaned = True
                        attempt.mailbox_secret = None
                        if attempt.scrub_timer is not None:
                            attempt.scrub_timer.cancel()
                            attempt.scrub_timer = None
                    except asyncio.CancelledError:
                        task = asyncio.current_task()
                        if task is not None and task.cancelling():
                            raise
                        failed = True
                    except Exception:
                        failed = True
            if failed or not attempt.daemon_cleaned or not attempt.mailbox_cleaned:
                raise ValueError("Remote MCP authorization cleanup is incomplete")
            self._mailbox_cleanup.pop(attempt.attempt_id, None)
            self._discarding.discard(attempt.attempt_id)
            if attempt.scrub_timer is not None:
                attempt.scrub_timer.cancel()
                attempt.scrub_timer = None
            attempt.mailbox_secret = None

    def _scrub_mailbox_secret(self, attempt: _Attempt) -> None:
        """Bound retention without treating an unreachable mailbox as cancelled."""
        remaining = attempt.expires + _CLEANUP_SECRET_GRACE - self._clock()
        if remaining > 0:
            attempt.scrub_timer = asyncio.get_running_loop().call_later(
                remaining, self._scrub_mailbox_secret, attempt
            )
            return
        attempt.mailbox_secret = None
        attempt.scrub_timer = None

    async def _abandon_safely(self, attempt: _Attempt) -> None:
        task = asyncio.create_task(self._abandon(attempt))
        self._track(task)
        await asyncio.shield(task)

    def _expire(self, attempt: _Attempt) -> None:
        task = asyncio.create_task(self._abandon(attempt))
        self._track(task)

    async def _find(self, session_id: str, server: str, attempt_id: str, owner: SessionReadContext) -> _Attempt:
        attempt = self._attempts.get(attempt_id)
        if (
            attempt is None
            or attempt.session_id != session_id
            or attempt.server != server
            or attempt.owner is not owner
        ):
            raise ValueError("Invalid or expired remote MCP authorization")
        if (
            self._closed
            or not self._owner_valid(owner)
            or self._clock() >= attempt.expires
            or self._get_session(session_id) is not attempt.session
        ):
            await self._abandon_safely(attempt)
            raise ValueError("Invalid or expired remote MCP authorization")
        return attempt

    async def complete(
        self,
        session_id: str,
        server: str,
        attempt_id: str,
        owner: SessionReadContext,
        state: str,
        issuer: str | None,
        code: str | None,
        error: str | None,
        *,
        _from_mailbox: bool = False,
    ) -> dict[str, Any]:
        if self._mailbox is not None and not _from_mailbox:
            raise ValueError("Remote MCP authorization must use its callback mailbox")
        attempt = await self._find(session_id, server, attempt_id, owner)
        value = code if code is not None else error
        if (
            attempt.exchange is not None
            or not isinstance(state, str)
            or not state.isascii()
            or len(state) > 8192
            or (code is None) == (error is None)
            or not isinstance(value, str)
            or not value
            or len(value) > (8192 if code is not None else 256)
            or any(not 32 <= ord(char) <= 126 for char in value)
            or (issuer is not None and (not isinstance(issuer, str) or not issuer or len(issuer) > 8192))
            or not secrets.compare_digest(state, attempt.state)
        ):
            raise ValueError("Invalid or expired remote MCP authorization")
        task = asyncio.create_task(
            attempt.session.state.complete_remote_mcp_authorization(
                server,
                attempt_id,
                state,
                issuer,
                code,
                error,
            )
        )
        attempt.exchange = task
        try:
            result = await asyncio.shield(task)
        except asyncio.CancelledError:
            cleanup = asyncio.create_task(self._abandon(attempt))
            self._track(cleanup)
            raise
        except InvalidRemoteMCPCallback:
            if self._attempts.get(attempt_id) is attempt:
                if (
                    self._owner_valid(owner)
                    and self._get_session(session_id) is attempt.session
                    and self._clock() < attempt.expires
                ):
                    attempt.exchange = None
                else:
                    try:
                        await self._abandon_safely(attempt)
                    except Exception:
                        pass
            raise ValueError("Remote MCP authorization could not be completed") from None
        except Exception:
            try:
                await self._abandon_safely(attempt)
            except Exception:
                pass
            raise ValueError("Remote MCP authorization could not be completed") from None
        if (
            self._attempts.get(attempt_id) is not attempt
            or not self._owner_valid(owner)
            or self._get_session(session_id) is not attempt.session
            or self._clock() >= attempt.expires
        ):
            await self._abandon_safely(attempt)
            raise ValueError("Invalid or expired remote MCP authorization")
        if not isinstance(result, dict) or result.get("status") not in ("connected", "denied"):
            await self._abandon_safely(attempt)
            raise ValueError("Remote MCP authorization could not be completed")
        self._remove(attempt)
        attempt.mailbox_secret = None
        return {"status": result["status"]}

    async def status(self, session_id: str, server: str, attempt_id: str, owner: SessionReadContext) -> dict[str, Any]:
        """Poll a mailbox only for its initiating phone and live session."""
        if self._mailbox is None:
            raise ValueError("Remote MCP callback mailbox is unavailable")
        attempt = await self._find(session_id, server, attempt_id, owner)
        async with attempt.mailbox_lock:
            await self._find(session_id, server, attempt_id, owner)
            if attempt.mailbox_secret is None:
                raise ValueError("Remote MCP callback mailbox is unavailable")
            try:
                result = await self._mailbox.poll(attempt.state, attempt.mailbox_secret)
            except asyncio.CancelledError:
                cleanup = asyncio.create_task(self._abandon(attempt))
                self._track(cleanup)
                raise
            except Exception:
                await self._abandon_safely(attempt)
                raise ValueError("Remote MCP callback mailbox is unavailable") from None
            await self._find(session_id, server, attempt_id, owner)
            if result is None:
                return {"status": "pending"}
            try:
                returned_state = result.get("state")
                if not isinstance(returned_state, str):
                    raise ValueError
                return await self.complete(
                    session_id, server, attempt_id, owner,
                    returned_state, result.get("issuer"), result.get("code"), result.get("error"),
                    _from_mailbox=True,
                )
            except asyncio.CancelledError:
                raise
            except Exception:
                await self._abandon_safely(attempt)
                raise ValueError("Remote MCP authorization could not be completed") from None

    async def cancel(self, session_id: str, server: str, attempt_id: str, owner: SessionReadContext) -> None:
        pending = self._mailbox_cleanup.get(attempt_id)
        if pending is not None:
            if (pending.session_id != session_id or pending.server != server or pending.owner is not owner
                    or not self._owner_valid(owner)):
                raise ValueError("Invalid or expired remote MCP authorization")
            await self._abandon_safely(pending)
            return
        attempt = await self._find(session_id, server, attempt_id, owner)
        await self._abandon_safely(attempt)

    async def revoke_context(self, owner: SessionReadContext) -> None:
        await asyncio.gather(
            *(self._abandon_safely(attempt) for attempt in
              [*self._attempts.values(), *self._mailbox_cleanup.values()] if attempt.owner is owner),
            return_exceptions=True,
        )

    async def close(self) -> None:
        self._closed = True
        try:
            await asyncio.gather(
                *(self._abandon_safely(attempt) for attempt in list(self._attempts.values())), return_exceptions=True
            )
            await asyncio.gather(*(done.wait() for done in tuple(self._start_done)))
            if self._cleanup_tasks:
                await asyncio.gather(*tuple(self._cleanup_tasks), return_exceptions=True)
            if self._mailbox_cleanup:
                await asyncio.gather(
                    *(self._abandon_safely(attempt) for attempt in tuple(self._mailbox_cleanup.values())),
                    return_exceptions=True,
                )
        finally:
            for attempt in (*self._attempts.values(), *self._mailbox_cleanup.values()):
                if attempt.scrub_timer is not None:
                    attempt.scrub_timer.cancel()
                    attempt.scrub_timer = None
                attempt.mailbox_secret = None
