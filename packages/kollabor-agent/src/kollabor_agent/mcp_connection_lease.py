"""Cross-process connection leases for a single remote MCP identity.

A removal guard excludes new connections while it checks every connection slot.
The guard is only a primitive: callers must acquire a slot before reading any
credentials and retain it until the connection has actually stopped.
"""

import asyncio
import hashlib
import os
import stat
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from typing import AsyncIterator, Iterator

from kollabor_config.file_lock import try_lock


class MCPConnectionBusy(RuntimeError):
    """Another connection is still using this server identity."""


class MCPStoredCredentialsExist(RuntimeError):
    """The identity has credentials that need explicit removal first."""


class MCPConnectionLease:
    """A process-owned slot that can be transferred to a connection."""

    def __init__(self, fd: int):
        self._fd: int | None = fd

    def close(self) -> None:
        if self._fd is not None:
            fd, self._fd = self._fd, None
            os.close(fd)


class MCPConnectionRegistry:
    """Allocate process-owned slots without deleting or reusing locked files."""

    MAX_CONNECTIONS = 64

    def __init__(self, root: Path, server_name: str, server_url: str):
        identity = hashlib.sha256(f"{server_name}\0{server_url}".encode()).hexdigest()
        self._directory = Path(root) / f"mcp-connections-{identity}"
        self._credential_lock = Path(root) / f"mcp-oauth-{identity}.lock"

    def _prepare(self) -> None:
        self._directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = self._directory.lstat()
        if not stat.S_ISDIR(info.st_mode) or (os.name != "nt" and (
            info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077
        )):
            raise RuntimeError("MCP connection coordination is unavailable")

    def _open(self, name: str, *, create: bool = True) -> int:
        flags = os.O_RDWR | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
        if create:
            flags |= os.O_CREAT
        fd = os.open(self._directory / name, flags, 0o600)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or (os.name != "nt" and (
                info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077
            )):
                raise RuntimeError("MCP connection coordination is unavailable")
        except BaseException:
            os.close(fd)
            raise
        return fd

    def _try_open_locked(self, name: str, *, create: bool = True) -> int | None:
        fd = self._open(name, create=create)
        try:
            if try_lock(fd):
                return fd
        except BaseException:
            os.close(fd)
            raise
        os.close(fd)
        return None

    def credentials_may_exist(self) -> bool:
        """Treat old, unavailable, or damaged credential state as still owned."""
        try:
            lock_info = self._credential_lock.lstat()
            if not stat.S_ISREG(lock_info.st_mode):
                return True
            has_lock = True
        except FileNotFoundError:
            has_lock = False
        except OSError:
            return True
        try:
            self._directory.lstat()
            self._prepare()
            fd = self._open("credentials.state", create=False)
            try:
                return os.read(fd, 64) != b"clean-v1"
            finally:
                os.close(fd)
        except FileNotFoundError:
            return has_lock
        except (OSError, RuntimeError):
            return True

    def _write_credential_state(self, state: bytes) -> None:
        self._prepare()
        fd = self._open("credentials.state")
        try:
            os.ftruncate(fd, 0)
            if os.write(fd, state) != len(state):
                raise OSError("MCP credential state could not be saved")
            os.fsync(fd)
        finally:
            os.close(fd)

    def mark_credentials_dirty(self) -> None:
        """Mark the identity before any new credential is persisted."""
        self._write_credential_state(b"dirty-v1")

    def mark_credentials_clean(self) -> None:
        """Call only after checked deletion while holding the exclusive guard."""
        self._write_credential_state(b"clean-v1")

    @contextmanager
    def try_definition_change(self) -> Iterator[None]:
        """Refuse a definition change if a connection is active or starting."""
        self._prepare()
        gate = self._try_open_locked("gate.lock")
        if gate is None:
            raise MCPConnectionBusy("MCP connection settings are busy")
        slots: list[int] = []
        try:
            for number in range(self.MAX_CONNECTIONS):
                try:
                    fd = self._try_open_locked(f"slot-{number:02d}.lock", create=False)
                except FileNotFoundError:
                    continue
                if fd is None:
                    raise MCPConnectionBusy("Disconnect active MCP sessions before changing the server")
                slots.append(fd)
            yield
        finally:
            for fd in slots:
                os.close(fd)
            os.close(gate)

    @asynccontextmanager
    async def _gate(self, *, wait: bool = True) -> AsyncIterator[None]:
        self._prepare()
        fd = self._open("gate.lock")
        try:
            while not try_lock(fd):
                if not wait:
                    raise MCPConnectionBusy("MCP connection settings are busy")
                await asyncio.sleep(0.05)
            yield
        finally:
            os.close(fd)

    async def acquire(self) -> MCPConnectionLease:
        slot = None
        try:
            async with self._gate(wait=False):
                for number in range(self.MAX_CONNECTIONS):
                    fd = self._try_open_locked(f"slot-{number:02d}.lock")
                    if fd is not None:
                        slot = fd
                        break
                if slot is None:
                    raise MCPConnectionBusy("Too many active MCP connections")
            lease = MCPConnectionLease(slot)
            slot = None
            return lease
        except BaseException:
            if slot is not None:
                os.close(slot)
            raise

    @asynccontextmanager
    async def connection(self) -> AsyncIterator[None]:
        lease = await self.acquire()
        try:
            yield
        finally:
            lease.close()

    @asynccontextmanager
    async def forget_guard(self) -> AsyncIterator[None]:
        """Exclude new connections and refuse removal while any slot is in use."""
        slots: list[int] = []
        async with self._gate():
            try:
                for number in range(self.MAX_CONNECTIONS):
                    fd = self._try_open_locked(f"slot-{number:02d}.lock")
                    if fd is None:
                        raise MCPConnectionBusy("Disconnect active MCP sessions before removing sign-in")
                    slots.append(fd)
                yield
            finally:
                for fd in slots:
                    os.close(fd)
