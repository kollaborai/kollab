"""Cross-process connection leases for a single remote MCP identity.

A removal guard excludes new connections while it checks every connection slot.
The guard is only a primitive: callers must acquire a slot before reading any
credentials and retain it until the connection has actually stopped.
"""

import asyncio
import hashlib
import os
import re
import secrets
import stat
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from typing import AsyncIterator, Awaitable, Callable, Iterator

from kollabor_config.file_lock import locked_file, try_lock
from kollabor_config.private_fs import check_private_dir, ensure_private_dir, open_nofollow, owned_private

MCP_OWNERSHIP_CHANGED_MESSAGE = (
    "MCP sign-in storage changed. Stop all Kollab processes on the agent computer. "
    "Keep the current files and restore the original sign-in storage if available."
)


class MCPConnectionOwnershipChanged(RuntimeError):
    """A previously owned OAuth directory no longer matches its record."""


def _sync_directory(path: Path) -> None:
    if hasattr(os, "O_DIRECTORY"):
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


@contextmanager
def _locked_ownership_record(path: Path):
    gate_path = path.parent / "gate.lock"
    with locked_file(gate_path, private=True) as gate:
        info = os.fstat(gate.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not owned_private(gate_path, info):
            raise RuntimeError("MCP credential ownership is unavailable")
        try:
            created_fd = open_nofollow(path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
        except FileExistsError:
            created_fd = None
        try:
            with locked_file(path, private=True) as stream:
                if created_fd is not None:
                    created, opened = os.fstat(created_fd), os.fstat(stream.fileno())
                    if (created.st_dev, created.st_ino) != (opened.st_dev, opened.st_ino):
                        raise RuntimeError("MCP credential ownership is unavailable")
                yield stream, created_fd is not None
        finally:
            if created_fd is not None:
                os.close(created_fd)


def _oauth_ownership(root: Path) -> None:
    """Refuse a replaced lock directory until its ownership is recovered."""
    root = root.parent.resolve() / root.name
    try:
        root.parent.lstat()
    except FileNotFoundError:
        ensure_private_dir(root.parent)
    else:
        if os.name == "nt":
            check_private_dir(root.parent)
        else:
            info = root.parent.lstat()
            if not stat.S_ISDIR(info.st_mode) or not owned_private(root.parent, info, mask=0o022):
                raise PermissionError("MCP credential ownership is unavailable")
    anchor_dir = root.parent / ".mcp-oauth-ownership"
    ensure_private_dir(anchor_dir)
    anchor = anchor_dir / hashlib.sha256(os.fsencode(root.name)).hexdigest()
    with _locked_ownership_record(anchor) as (stream, created):
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not owned_private(anchor, info):
            raise RuntimeError("MCP credential ownership is unavailable")
        stream.seek(0)
        try:
            record = stream.read(513)
        except (OSError, UnicodeError) as exc:
            raise RuntimeError("MCP credential ownership is unavailable") from exc
        if len(record) > 512 or (not record and not created):
            raise RuntimeError("MCP credential ownership is unavailable")
        try:
            if record:
                try:
                    root_info = root.lstat()
                except FileNotFoundError:
                    raise MCPConnectionOwnershipChanged("MCP credential ownership changed") from None
                if not stat.S_ISDIR(root_info.st_mode) or not owned_private(root, root_info):
                    raise RuntimeError("MCP credential ownership is unavailable")
            else:
                ensure_private_dir(root)
                root_info = root.lstat()
            marker = root / ".mcp-ownership-id"
            try:
                marker_info = marker.lstat()
            except FileNotFoundError:
                if record:
                    raise MCPConnectionOwnershipChanged("MCP credential ownership changed") from None
                flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0)
                fd = os.open(marker, flags, 0o600)
                try:
                    value = secrets.token_hex(32).encode("ascii")
                    if os.write(fd, value) != len(value):
                        raise OSError("Could not save MCP ownership")
                    os.fsync(fd)
                finally:
                    os.close(fd)
                marker_info = marker.lstat()
            else:
                if not record:
                    raise RuntimeError("MCP credential ownership is unavailable")
            if (not stat.S_ISREG(marker_info.st_mode) or marker_info.st_nlink != 1
                    or not owned_private(marker, marker_info)):
                raise RuntimeError("MCP credential ownership is unavailable")
            with locked_file(marker, "r+", private=True) as marker_stream:
                value = marker_stream.read(65)
                os.fsync(marker_stream.fileno())
            if not re.fullmatch(r"[0-9a-f]{64}", value) or not root_info.st_ino:
                raise RuntimeError("MCP credential ownership is unavailable")
            expected = f"{root_info.st_dev}:{root_info.st_ino}:{value}"
            if record and record != expected:
                raise MCPConnectionOwnershipChanged("MCP credential ownership changed")
            if not record:
                stream.write(expected)
                stream.flush()
            os.fsync(stream.fileno())
            _sync_directory(root)
            _sync_directory(anchor_dir)
            _sync_directory(root.parent)
        except (OSError, ValueError) as exc:
            raise RuntimeError("MCP credential ownership is unavailable") from exc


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
        self._root = Path(root)
        self._directory = self._root / f"mcp-connections-{identity}"
        self._credential_lock = self._root / f"mcp-oauth-{identity}.lock"

    def ensure_ownership(self) -> None:
        _oauth_ownership(self._root)

    def _prepare(self) -> None:
        self.ensure_ownership()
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
            self.ensure_ownership()
        except (OSError, RuntimeError):
            return True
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
            # The state file and its identity directory may both be new. Make
            # their directory entries durable before any secret is persisted.
            _sync_directory(self._directory)
            _sync_directory(self._root)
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
        stop = None
        try:
            stop = self._try_open_locked("stop.lock")
            if stop is None:
                raise MCPConnectionBusy("MCP connection settings are busy")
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
            if stop is not None:
                os.close(stop)
            os.close(gate)

    @contextmanager
    def _drain_operation(self) -> Iterator[str]:
        """Publish a fresh owner-held nonce while excluding any older stop."""
        stop = self._try_open_locked("stop.lock")
        if stop is None:
            raise MCPConnectionBusy("MCP connection settings are busy")
        owner = None
        try:
            owner = self._try_open_locked("stop-owner.lock")
            if owner is None:
                raise MCPConnectionBusy("MCP connection settings are busy")
            nonce = secrets.token_hex(32)
            os.ftruncate(owner, 0)
            if os.write(owner, nonce.encode("ascii")) != 64:
                raise OSError("MCP stop operation could not be saved")
            os.fsync(owner)
        except BaseException:
            if owner is not None:
                os.close(owner)
            raise
        finally:
            os.close(stop)
        try:
            yield nonce
        finally:
            os.close(owner)

    @asynccontextmanager
    async def stop_guard(self, operation_id: str) -> AsyncIterator[None]:
        """Permit a stop only while its owner and operation are still current."""
        if not isinstance(operation_id, str) or re.fullmatch(r"[0-9a-f]{64}", operation_id) is None:
            raise ValueError("Invalid MCP stop operation")
        await asyncio.to_thread(self._prepare)
        stop = self._try_open_locked("stop.lock")
        if stop is None:
            raise MCPConnectionBusy("MCP connection settings are busy")
        owner = None
        try:
            try:
                owner = self._open("stop-owner.lock", create=False)
            except FileNotFoundError:
                raise ValueError("MCP stop operation expired") from None
            if try_lock(owner):
                raise ValueError("MCP stop operation expired")
            os.lseek(owner, 0, os.SEEK_SET)
            token = os.read(owner, 65)
            if not secrets.compare_digest(token, operation_id.encode("ascii")):
                raise ValueError("MCP stop operation expired")
            yield
        finally:
            if owner is not None:
                os.close(owner)
            os.close(stop)

    @asynccontextmanager
    async def _gate(self, *, wait: bool = True) -> AsyncIterator[None]:
        await asyncio.to_thread(self._prepare)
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
                stop = self._try_open_locked("stop.lock")
                if stop is None:
                    raise MCPConnectionBusy("MCP connection settings are busy")
                try:
                    for number in range(self.MAX_CONNECTIONS):
                        fd = self._try_open_locked(f"slot-{number:02d}.lock")
                        if fd is not None:
                            slot = fd
                            break
                    if slot is None:
                        raise MCPConnectionBusy("Too many active MCP connections")
                finally:
                    os.close(stop)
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
    async def forget_guard(
        self, *, drain: Callable[[str], Awaitable[None]] | None = None, wait: bool = True,
    ) -> AsyncIterator[None]:
        """Block new connections, optionally drain old ones, then claim every slot."""
        slots: list[int] = []
        async with self._gate(wait=wait):
            if drain is not None:
                with self._drain_operation() as operation_id:
                    task = asyncio.ensure_future(drain(operation_id))
                    try:
                        await asyncio.shield(task)
                    except asyncio.CancelledError:
                        # Keep the gate until the coordinator finishes.
                        while not task.done():
                            try:
                                await asyncio.shield(task)
                            except asyncio.CancelledError:
                                continue
                            except Exception:
                                break
                        try:
                            task.result()
                        except (Exception, asyncio.CancelledError):
                            pass
                        raise
            stop = self._try_open_locked("stop.lock")
            if stop is None:
                raise MCPConnectionBusy("MCP connection settings are busy")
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
                os.close(stop)
