"""Device- and session-bound lifecycle for remote MCP authorization attempts."""

import asyncio
import hashlib
import logging
import math
import re
import secrets
import time
from dataclasses import dataclass, field
from typing import Any, Callable
from urllib.parse import parse_qs, urlsplit

from kollabor_agent.mcp_oauth import InvalidRemoteMCPCallback, validate_remote_callback_uri
from kollabor_rpc import RpcMethodNotFound

from .handover import process_matches
from .mcp_callback_mailbox_client import CallbackMailboxClient
from .mcp_recovery_journal import MCPRecoveryJournal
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
    durable: bool = False
    daemon: Any = field(default=None, repr=False)
    rpc_state: Any = field(default=None, repr=False)
    daemon_pid: int = 0
    daemon_started: float = 0.0
    agent_image: str = ""
    endpoint_identity: str = ""
    recovery_scope: str = ""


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
        journal: MCPRecoveryJournal | None = None,
    ):
        self.callback_uri = validate_remote_callback_uri(callback_uri)
        if ttl <= 0 or limit <= 0:
            raise ValueError("Invalid remote MCP authorization limits")
        self._get_session = get_session
        self._clock = clock
        self._ttl = ttl
        self._limit = limit
        self._mailbox = mailbox
        self._journal = journal
        self._recovery_lock = asyncio.Lock()
        self._starting = 0
        self._start_done: set[asyncio.Event] = set()
        self._start_slots: dict[asyncio.Event, tuple[str, str]] = {}
        self._starting_servers: set[tuple[str, str]] = set()
        self._starting_operations: set[str] = set()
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

    def attach_journal(self, journal: MCPRecoveryJournal) -> None:
        """Attach an already claimed journal before accepting authorization work."""
        if self._closed or self._journal is not None or self._starting or self._attempts or self._mailbox_cleanup:
            raise ValueError("Remote MCP recovery is unavailable")
        journal.snapshot()
        self._journal = journal

    def start_recovery(self) -> asyncio.Task:
        """Run startup cleanup without holding unrelated server requests."""
        if self._journal is None or self._closed:
            raise ValueError("Remote MCP recovery is unavailable")
        task = asyncio.create_task(self.recover_pending())
        self._track(task)
        return task

    @staticmethod
    def _record_blocks_server(record: dict[str, Any], session_id: str, endpoint: str, session: Any) -> bool:
        daemon = getattr(session, "daemon", None)
        started = getattr(daemon, "process_started_at", None)
        same_daemon = (daemon is not None and getattr(daemon, "pid", None) == record["pid"]
                       and type(started) in (int, float) and math.isfinite(started)
                       and math.isclose(started, record["started_at"], rel_tol=0.0, abs_tol=0.02)
                       and getattr(daemon, "_daemon_image", None) == record["agent_id"])
        return ((record["session_id"] == session_id and not same_daemon)
                or (same_daemon and record["server_identity"] == endpoint))

    async def _reserve_start(
        self, session_id: str, server: str, owner: SessionReadContext, session: Any,
    ) -> _Attempt:
        if self._journal is None:
            raise ValueError("Remote MCP recovery storage is unavailable")
        daemon = getattr(session, "daemon", None)
        pid = getattr(daemon, "pid", None)
        started = getattr(daemon, "process_started_at", None)
        image = getattr(daemon, "_daemon_image", None)
        if (type(pid) is not int or pid <= 0 or type(started) not in (int, float)
                or not 0 < started <= 253402300799 or not math.isfinite(started)
                or not isinstance(image, str) or re.fullmatch(r"[A-Za-z0-9_-]{1,128}", image) is None):
            raise ValueError("Remote MCP agent identity is unavailable")
        state = session.state
        if daemon.state is not state:
            raise ValueError("Remote MCP agent identity is unavailable")
        recovery_scope = self._journal.scope_identity()
        if await state.fenced_mcp_recovery_scope() != recovery_scope:
            raise ValueError("Remote MCP recovery storage does not match the agent")
        endpoint_identity = await state.fenced_mcp_server_identity(server)
        if not isinstance(endpoint_identity, str) or re.fullmatch(r"[a-f0-9]{64}", endpoint_identity) is None:
            raise ValueError("MCP server identity is unavailable")
        if self._mailbox is None:
            service_identity = hashlib.sha256(b"kollab-mcp-manual\0" + self.callback_uri.encode("ascii")).hexdigest()
        else:
            service_identity = await self._mailbox.service_identity()
        if (not isinstance(service_identity, str) or re.fullmatch(r"[a-f0-9]{64}", service_identity) is None
                or not await asyncio.to_thread(process_matches, pid, started)):
            raise ValueError("Remote MCP authorization is unavailable")
        if (self._closed or not self._owner_valid(owner)
                or self._get_session(session_id) is not session or session.daemon is not daemon
                or daemon.pid != pid or daemon.process_started_at != started or daemon._daemon_image != image
                or daemon.state is not state or self._journal.scope_identity() != recovery_scope):
            raise ValueError("Remote MCP authorization is unavailable")
        blocked = [record for record in self._journal.snapshot()
                   if self._record_blocks_server(record, session_id, endpoint_identity, session)]
        if blocked:
            if self._recovery_lock.locked():
                raise ValueError("Remote MCP authorization cleanup is incomplete")
            await self.recover_pending({record["operation_id"] for record in blocked}, candidate_session_id=session_id)
            if (self._closed or not self._owner_valid(owner) or self._get_session(session_id) is not session
                    or session.daemon is not daemon or daemon.state is not state or daemon._daemon_image != image):
                raise ValueError("Remote MCP authorization is unavailable")
            if any(self._record_blocks_server(record, session_id, endpoint_identity, session)
                   for record in self._journal.snapshot()):
                raise ValueError("Remote MCP authorization cleanup is incomplete")
        operation = secrets.token_urlsafe(24)
        attempt = _Attempt(
            operation, session_id, session, server, owner, "", self._clock() + self._ttl,
            mailbox_cleaned=True, durable=True, daemon=daemon, rpc_state=state,
            daemon_pid=pid, daemon_started=started, agent_image=image, endpoint_identity=endpoint_identity,
            recovery_scope=recovery_scope,
        )
        self._journal.reserve(
            operation, session_id, endpoint_identity, image, pid, started, service_identity,
        )
        self._starting_operations.add(operation)
        return attempt

    def _retain_cleanup(self, attempt: _Attempt) -> None:
        if self._attempts.get(attempt.attempt_id) is not attempt:
            self._discarding.add(attempt.attempt_id)
            self._mailbox_cleanup[attempt.attempt_id] = attempt

    def _same_attempt_daemon(self, attempt: _Attempt) -> bool:
        daemon, session, state = attempt.daemon, attempt.session, attempt.rpc_state
        return (self._get_session(attempt.session_id) is session and session.daemon is daemon
                and daemon.state is state and daemon.pid == attempt.daemon_pid
                and daemon.process_started_at == attempt.daemon_started and daemon._daemon_image == attempt.agent_image)

    async def _settle_durable_daemon(self, attempt: _Attempt) -> None:
        if (self._journal is None or not attempt.durable or not self._same_attempt_daemon(attempt)
                or not await asyncio.to_thread(process_matches, attempt.daemon_pid, attempt.daemon_started)):
            raise ValueError("Remote MCP authorization cleanup is incomplete")
        if not self._same_attempt_daemon(attempt):
            raise ValueError("Remote MCP authorization cleanup is incomplete")
        await attempt.rpc_state.abandon_fenced_remote_mcp_authorization(None, attempt.attempt_id)
        if not self._same_attempt_daemon(attempt):
            raise ValueError("Remote MCP authorization cleanup is incomplete")
        self._journal.confirm_daemon_settled(attempt.attempt_id)

    async def _recover_daemon(self, record: dict[str, Any], candidate_session_id: str | None = None) -> bool:
        session_id = candidate_session_id or record["session_id"]
        session = self._get_session(session_id)
        daemon = getattr(session, "daemon", None)
        if (session is None or daemon is None or getattr(daemon, "pid", None) != record["pid"]
                or getattr(daemon, "_daemon_image", None) != record["agent_id"]):
            return False
        started = getattr(daemon, "process_started_at", None)
        if (type(started) not in (int, float) or not math.isfinite(started)
                or not math.isclose(started, record["started_at"], rel_tol=0.0, abs_tol=0.02)
                or not await asyncio.to_thread(process_matches, record["pid"], record["started_at"])):
            return False
        if (self._get_session(session_id) is not session or session.daemon is not daemon
                or getattr(daemon, "_daemon_image", None) != record["agent_id"]):
            return False
        state = session.state
        if getattr(daemon, "state", None) is not state:
            return False
        async with asyncio.timeout(65):
            await state.abandon_fenced_remote_mcp_authorization(None, record["operation_id"])
        return (self._get_session(session_id) is session and session.daemon is daemon
                and getattr(daemon, "state", None) is state
                and getattr(daemon, "_daemon_image", None) == record["agent_id"])

    async def recover_pending(
        self, operations: set[str] | None = None, *, candidate_session_id: str | None = None,
    ) -> dict[str, int]:
        """Settle durable records only after each independent cleanup acknowledgement."""
        if self._journal is None:
            raise ValueError("Remote MCP recovery storage is unavailable")
        async with self._recovery_lock:
            records = self._journal.snapshot()
            if self._closed:
                raise ValueError("Remote MCP recovery is unavailable")
            recovered = 0
            for record in records:
                operation = record["operation_id"]
                if operations is not None and operation not in operations:
                    continue
                if (operation in self._starting_operations or operation in self._attempts
                        or operation in self._mailbox_cleanup):
                    continue
                daemon_done = record["daemon_settled"]
                mailbox_done = record["mailbox_settled"]
                if not daemon_done:
                    try:
                        daemon_done = await self._recover_daemon(record, candidate_session_id)
                    except Exception:
                        daemon_done = False
                    if daemon_done:
                        self._journal.confirm_daemon_settled(operation)
                if not mailbox_done and self._mailbox is not None:
                    try:
                        identity = await self._mailbox.service_identity()
                        if not isinstance(identity, str) or not secrets.compare_digest(
                            identity, record["service_identity"]
                        ):
                            raise ValueError
                        async with asyncio.timeout(15):
                            await self._mailbox.abandon_digest(record["state_digest"])
                        mailbox_done = True
                    except Exception:
                        mailbox_done = False
                    if mailbox_done:
                        self._journal.confirm_mailbox_settled(operation)
                if daemon_done and mailbox_done:
                    self._journal.finish(operation)
                    recovered += 1
            return {"recovered": recovered, "pending": len(self._journal.snapshot())}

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
            slot = self._start_slots.pop(done, None)
            if slot is not None:
                self._starting_servers.discard(slot)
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
        if (self._closed or not self._owner_valid(owner)
                or self._get_session(session_id) is not session
                or len(self._attempts) + len(self._discarding) + self._starting >= self._limit):
            raise ValueError("Remote MCP authorization is unavailable")
        slot = (session_id, server)
        if slot in self._starting_servers:
            raise ValueError("Remote MCP authorization is already starting")
        self._starting += 1
        start_done = asyncio.Event()
        self._start_done.add(start_done)
        self._start_slots[start_done] = slot
        self._starting_servers.add(slot)
        cleanup_owns_reservation = False
        durable_attempt: _Attempt | None = None
        reserved_operation: str | None = None
        task: asyncio.Task | None = None
        try:
            try:
                async with asyncio.timeout(45):
                    async with session._mcp_lock:
                        if self._journal is not None:
                            durable_attempt = await self._reserve_start(session_id, server, owner, session)
                            reserved_operation = durable_attempt.attempt_id
                        if durable_attempt is not None:
                            if not self._same_attempt_daemon(durable_attempt):
                                raise ValueError("Remote MCP agent identity changed")
                            task = asyncio.create_task(durable_attempt.rpc_state.begin_fenced_remote_mcp_authorization(
                                server, self.callback_uri, durable_attempt.attempt_id,
                                durable_attempt.endpoint_identity, durable_attempt.recovery_scope,
                            ))
                        else:
                            task = asyncio.create_task(
                                session.state.begin_remote_mcp_authorization(server, self.callback_uri)
                            )
                        try:
                            result = await asyncio.shield(task)
                        except asyncio.CancelledError:
                            if durable_attempt is None:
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
            if durable_attempt is not None and candidate != durable_attempt.attempt_id:
                raise ValueError("Invalid remote MCP authorization")
            if isinstance(candidate, str) and (candidate in self._attempts or candidate in self._discarding):
                raise ValueError("Invalid remote MCP authorization")
            if (self._closed or not self._owner_valid(owner) or self._get_session(session_id) is not session
                    or (durable_attempt is not None and not self._same_attempt_daemon(durable_attempt))):
                if durable_attempt is None:
                    await self._abandon_result_safely(session_id, session, server, owner, result)
                raise ValueError("Remote MCP authorization is unavailable")
            if (isinstance(result, dict) and result.get("status") in ("connected", "authorization_required")
                    and result.get("callback_uri") != self.callback_uri):
                if durable_attempt is None:
                    await self._abandon_result_safely(session_id, session, server, owner, result)
                raise RemoteMCPCallbackMismatch("Invalid remote MCP authorization")
            if isinstance(result, dict) and result.get("status") == "connected":
                if durable_attempt is not None:
                    assert self._journal is not None
                    self._journal.confirm_daemon_settled(durable_attempt.attempt_id)
                    self._journal.finish(durable_attempt.attempt_id)
                    durable_attempt = None
                return {"status": "connected"}
            try:
                attempt_id, url, state = self._challenge(result, self.callback_uri)
                if result.get("status") != "authorization_required" or attempt_id in self._attempts:
                    raise ValueError
            except Exception:
                if durable_attempt is None:
                    await self._abandon_result_safely(session_id, session, server, owner, result)
                raise ValueError("Invalid remote MCP authorization") from None
            attempt = durable_attempt or _Attempt(
                attempt_id, session_id, session, server, owner, state, self._clock() + self._ttl
            )
            attempt.state = state
            self._attempts[attempt_id] = attempt
            loop = asyncio.get_running_loop()
            attempt.timer = loop.call_later(self._ttl, self._expire, attempt)
            if self._mailbox is not None:
                attempt.mailbox_secret = secrets.token_urlsafe(32)
                if attempt.durable:
                    assert self._journal is not None
                    self._journal.mark_mailbox_arming(attempt_id, hashlib.sha256(state.encode("ascii")).hexdigest())
                    attempt.mailbox_cleaned = False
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
                    if durable_attempt is None:
                        await self._abandon_safely(attempt)
                    raise ValueError("Remote MCP authorization could not start") from None
                if (
                    self._closed or not self._owner_valid(owner)
                    or self._get_session(session_id) is not session
                    or self._attempts.get(attempt_id) is not attempt
                    or self._clock() >= attempt.expires
                ):
                    if durable_attempt is None:
                        await self._abandon_safely(attempt)
                    raise ValueError("Remote MCP authorization is unavailable")
            return {
                "status": "authorization_required",
                "attempt_id": attempt_id,
                "authorization_url": url,
                "callback_uri": self.callback_uri,
            }
        except BaseException:
            if durable_attempt is not None and not cleanup_owns_reservation:
                self._retain_cleanup(durable_attempt)
                cleanup = asyncio.create_task(self._abandon(durable_attempt))
                self._track(cleanup)
                try:
                    await asyncio.shield(cleanup)
                except (Exception, asyncio.CancelledError):
                    pass
                if task is not None:
                    if not task.done():
                        task.cancel()
                    task.add_done_callback(lambda done: None if done.cancelled() else done.exception())
            raise
        finally:
            if reserved_operation is not None:
                self._starting_operations.discard(reserved_operation)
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
                    if attempt.durable:
                        if not attempt.daemon_cleaned:
                            await self._settle_durable_daemon(attempt)
                            attempt.daemon_cleaned = True
                    else:
                        await attempt.session.state.abandon_mcp_authorization_start(attempt.server, attempt.attempt_id)
                if attempt.durable:
                    assert self._journal is not None
                    self._journal.finish(attempt.attempt_id)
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
                        if attempt.durable:
                            await self._settle_durable_daemon(attempt)
                        else:
                            await attempt.session.state.abandon_mcp_authorization_start(
                                attempt.server, attempt.attempt_id
                            )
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
                        if attempt.durable:
                            assert self._journal is not None
                            self._journal.confirm_mailbox_settled(attempt.attempt_id)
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
            if attempt.durable:
                assert self._journal is not None
                self._journal.finish(attempt.attempt_id)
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
            or (attempt.durable and not self._same_attempt_daemon(attempt))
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
        if attempt.durable:
            task = asyncio.create_task(attempt.rpc_state.complete_fenced_remote_mcp_authorization(
                server, attempt_id, attempt.endpoint_identity, state, issuer, code, error,
            ))
        else:
            task = asyncio.create_task(attempt.session.state.complete_remote_mcp_authorization(
                server, attempt_id, state, issuer, code, error,
            ))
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
            or (attempt.durable and not self._same_attempt_daemon(attempt))
        ):
            await self._abandon_safely(attempt)
            raise ValueError("Invalid or expired remote MCP authorization")
        if not isinstance(result, dict) or result.get("status") not in ("connected", "denied"):
            await self._abandon_safely(attempt)
            raise ValueError("Remote MCP authorization could not be completed")
        if attempt.durable:
            assert self._journal is not None
            self._journal.confirm_daemon_settled(attempt.attempt_id)
            if self._mailbox is not None:
                self._journal.confirm_mailbox_settled(attempt.attempt_id)
            self._journal.finish(attempt.attempt_id)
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
        # Do not close the mailbox or release journal ownership while recovery
        # is awaiting an independently verified cleanup acknowledgement.
        async with self._recovery_lock:
            pass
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
