"""Presence system - heartbeat files and agent discovery."""

import asyncio
import json
import logging
import os
import re
import stat
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path
from typing import Dict, List, Optional

from kollabor_agent.runtime import AgentRuntime, process_start_token
from kollabor_config.hub_paths import hub_socket_root

from .file_lock import locked_file

logger = logging.getLogger(__name__)


def _system_home_directory() -> Path:
    """Return the account's home without trusting an overridable HOME value."""
    if os.name != "nt":
        try:
            import pwd

            return Path(pwd.getpwuid(os.getuid()).pw_dir)
        except (AttributeError, ImportError, KeyError, OSError):
            pass
    return Path.home()


def _strict_directory_children(directory: Path) -> List[Path]:
    """List child directories; only a missing optional root counts as empty."""
    try:
        entries = os.scandir(directory)
    except FileNotFoundError:
        return []
    with entries:
        children = []
        for entry in entries:
            if entry.is_symlink():
                raise RuntimeError(f"refusing symlinked entry in {directory}: {entry.name}")
            if entry.is_dir():
                children.append(Path(entry.path))
        return children


def all_presence_dirs(
    extra_dirs: Optional[List[Path]] = None, *, strict: bool = False
) -> List[Path]:
    """Return known current and legacy presence directories without creating them.

    Presence is normally under ``~/.kollab/projects/*/hub/presence`` or the
    legacy ``~/.kollab/hub/presence``. Include the effective config root and
    the OS account home so an ``env HOME=...`` wrapper cannot hide existing
    agents. The shared socket root holds current colocated presence and may also
    contain older layouts; validate it before trusting files beneath it. Strict
    callers receive directory-scan and trust failures instead of a partial
    root list; missing optional directories remain empty.
    """
    from kollabor_config.config_utils import get_config_directory

    config_roots = {Path(get_config_directory())}
    if os.environ.get("KOLLAB_RUNTIME_CHANNEL") != "dev":
        config_roots.add(_system_home_directory() / ".kollab")
    candidates = set(extra_dirs or [])

    for root in config_roots:
        candidates.update({root / "presence", root / "hub" / "presence"})
        projects_root = root / "projects"
        if strict:
            project_dirs = _strict_directory_children(projects_root)
            candidates.update(project_dir / "presence" for project_dir in project_dirs)
            candidates.update(
                project_dir / "hub" / "presence" for project_dir in project_dirs
            )
        else:
            candidates.update(projects_root.glob("*/presence"))
            candidates.update(projects_root.glob("*/hub/presence"))

    socket_roots = {socket_dir_root(), Path(hub_socket_root())}
    if os.name == "nt" and os.environ.get("KOLLAB_RUNTIME_CHANNEL") != "dev":
        socket_roots.add(_system_home_directory() / ".kollab" / "hub-sockets")

    for root in socket_roots:
        if strict:
            try:
                info = root.lstat()
            except FileNotFoundError:
                continue
            if not stat.S_ISDIR(info.st_mode):
                raise RuntimeError(f"refusing non-directory shared hub root {root}")
            if os.name != "nt" and (
                info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077
            ):
                raise RuntimeError(f"refusing untrusted shared hub root {root}")
        elif root.is_symlink():
            logger.debug("Skipping symlinked shared hub root %s", root)
            continue
        try:
            if not strict or os.name == "nt":
                secure_socket_dir(root, create=False)
        except (OSError, RuntimeError) as exc:
            if strict:
                raise
            logger.debug("Skipping untrusted shared hub root %s: %s", root, exc)
            continue

        # Current shared presence is colocated with sockets; older layouts may
        # use nested presence directories.
        candidates.update({root, root / "presence", root / "hub" / "presence"})
        if strict:
            children = _strict_directory_children(root)
        elif root.is_dir():
            try:
                children = list(root.iterdir())
            except OSError:
                children = []
        else:
            children = []
        for child in children:
            if strict:
                info = child.lstat()
                if stat.S_ISLNK(info.st_mode):
                    raise RuntimeError(f"refusing symlinked entry in shared hub root {child}")
                if not stat.S_ISDIR(info.st_mode):
                    continue
                if os.name != "nt" and (
                    info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077
                ):
                    raise RuntimeError(f"refusing untrusted shared hub directory {child}")
            else:
                if child.is_symlink() or not child.is_dir():
                    continue
            candidates.update({child, child / "presence", child / "hub" / "presence"})

    return sorted(candidates, key=str)


def socket_dir_root() -> Path:
    """Return the selected shared Hub socket root."""
    override = globals().get("SOCKET_DIR_ROOT")
    return Path(override) if override is not None else hub_socket_root()


def __getattr__(name: str) -> Path:
    if name == "SOCKET_DIR_ROOT":
        return socket_dir_root()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def secure_socket_dir(path: Path, *, create: bool = True) -> Path:
    """Use ``path`` for hub sockets only when this user owns it, mode 0700.

    ``mkdir(mode=0o700)`` never tightens a directory that already exists, so a
    pre-created world-writable socket dir would leave every agent socket
    replaceable by another local user. A dir we own gets chmod 0700; another
    user's is refused with an error naming it. ``create=False`` only validates
    a dir that already exists (read-side callers must not create it).
    """
    if os.name == "nt":
        return _secure_socket_dir_windows(path, create=create)
    if create:
        path.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return path
    if info.st_uid != os.getuid():
        raise RuntimeError(
            f"{path} is owned by uid {info.st_uid}, not this user; "
            "refusing to use it for hub sockets"
        )
    if stat.S_IMODE(info.st_mode) & 0o077:
        os.chmod(path, 0o700)
    return path


def _secure_socket_dir_windows(path: Path, *, create: bool) -> Path:
    """Windows: the folder must be private to this user (owner and DACL, no junctions on the way)."""
    from kollabor_config import private_fs

    try:
        if create:
            private_fs.ensure_private_dir(path)
        elif path.exists():
            private_fs.check_private_dir(path)
    except PermissionError as exc:
        raise RuntimeError(f"refusing {path} for hub sockets: {exc}") from exc
    return path


def get_hub_dir() -> Path:
    """Get the HOME-backed hub metadata directory, creating if needed.

    By default, metadata is siloed under ~/.kollab/projects/<encoded>/hub/;
    KOLLAB_HUB_PROJECT_SCOPED explicitly false selects ~/.kollab/hub/ instead.
    On POSIX, live presence and sockets use the separate shared runtime root
    under /tmp/kollabor-hub. Windows keeps presence in this per-user state tree.
    """
    from kollabor_config.config_utils import get_config_directory

    from .project_scope import get_project_hub_dir, is_project_scoped

    if is_project_scoped():
        return get_project_hub_dir()

    hub_dir = get_config_directory() / "hub"
    hub_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    return hub_dir


def get_presence_dir() -> Path:
    """Get the current hub presence directory.

    POSIX sockets and their presence records share the project-hashed runtime
    directory, which is intentionally independent of HOME. Windows retains its
    existing per-user state location.
    """
    if os.name == "nt":
        directory = get_hub_dir() / "presence"
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        return directory
    return secure_socket_dir(get_socket_dir())


def _legacy_presence_dir() -> Optional[Path]:
    """Return this HOME's pre-shared-root presence directory, if applicable."""
    if os.name == "nt":
        return None

    from kollabor_config.config_utils import get_config_directory, get_project_data_dir

    from .project_scope import is_project_scoped, resolve_project_root

    if is_project_scoped():
        base = get_project_data_dir(resolve_project_root())
    else:
        base = get_config_directory()
    return base / "hub" / "presence"


def _presence_directories(primary: Path) -> List[Path]:
    """Current shared location first, then any same-HOME pre-upgrade records."""
    directories = [primary]
    legacy = _legacy_presence_dir()
    if legacy is not None and legacy != primary and legacy.is_dir():
        directories.append(legacy)
    return directories


def _presence_files(primary: Path):
    """Yield JSON records, preferring the new shared location on name clashes."""
    seen: set[str] = set()
    for directory in _presence_directories(primary):
        try:
            for path in directory.glob("*.json"):
                if path.name in seen:
                    continue
                if directory != primary:
                    from .project_scope import is_project_scoped, resolve_project_root

                    if is_project_scoped():
                        try:
                            data = json.loads(path.read_text())
                            project = data.get("project")
                            if not isinstance(project, str) or not Path(project).is_absolute():
                                continue
                            if Path(project).resolve() != resolve_project_root():
                                continue
                        except (OSError, ValueError, TypeError, AttributeError):
                            continue
                seen.add(path.name)
                yield path
        except OSError:
            continue


def get_messages_dir() -> Path:
    """Get the messages directory."""
    d = get_hub_dir() / "messages"
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    return d


def get_socket_dir() -> Path:
    """Get the platform's Hub endpoint directory.

    When project-scoped, sockets live under a per-project subdir keyed
    by a short hash of the project id (full project id would blow the
    104-byte unix socket path limit on macOS). Both levels must be owned
    by this user with mode 0700 (see ``secure_socket_dir``).
    """
    from .project_scope import get_project_socket_key, is_project_scoped

    if is_project_scoped():
        root = secure_socket_dir(socket_dir_root())
        return secure_socket_dir(root / get_project_socket_key())
    return secure_socket_dir(socket_dir_root())


def pid_alive(pid: int) -> bool:
    """True while ``pid`` runs.

    An exited process stays a zombie until its parent reaps it, and
    os.kill(pid, 0) succeeds on a zombie. The default launch forks the agent
    daemon from the attached window, so a stop sent from another shell finds
    the window's unreaped daemon. Reap our own child first, then ask the
    process table about anyone else's.
    """
    if not pid:
        return False
    if os.name == "nt":  # no zombies, and os.kill(pid, 0) sends Ctrl+C there (#268)
        from kollabor_config import proc_ctl

        return proc_ctl.pid_alive(pid)
    try:
        if os.waitpid(pid, os.WNOHANG)[0]:
            return False  # our own child, reaped now
    except ChildProcessError:
        pass  # not our child
    try:
        os.kill(pid, 0)
    except (OSError, ProcessLookupError):
        return False
    import psutil

    try:
        return psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return False
    except psutil.Error:
        return True


def _owner_gone(agent: "AgentRuntime") -> bool:
    """True only when ``agent``'s pid is provably no longer its process.

    That is a zombie (it exited and nobody reaped it), or a pid now held by a
    process other than the one that stamped the record: the owner wrote its own
    kernel start (``start_token``) and the process at the pid now has a different
    one. The comparison is for equality of values the kernel recorded, never of a
    wall-clock time, so a clock step cannot make a live owner look replaced.
    Neither a silent socket nor a long heartbeat proves any of it: a busy owner
    looks the same (#575). A record with no token, or a start that cannot be
    read, keeps the record.
    """
    import psutil

    try:
        if psutil.Process(agent.pid).status() == psutil.STATUS_ZOMBIE:
            return True
    except psutil.NoSuchProcess:
        return True
    except (psutil.Error, OSError, ValueError):
        return False
    recorded = agent.start_token
    if not recorded:
        return False
    current = process_start_token(agent.pid)
    return current is not None and current != recorded


STALL_AFTER_SECONDS = 15 * 60
"""An idle agent holding an open task is flagged stalled after this long."""

_STALL_IDLE_STATES = {"idle", "ready"}
"""Lifecycle states that count as idle for stall detection. ``waiting`` is a
deliberate park state (peer reply, question, scheduled wait) and is excluded."""


def stall_status(data: dict, *, now: Optional[float] = None, threshold: float = STALL_AFTER_SECONDS) -> Optional[str]:
    """Stall marker for one presence record, or None when it looks healthy.

    Fires only when the agent is idle-class, holds a non-empty current task,
    and its ``state_changed_at`` timestamp is older than ``threshold``
    seconds. Anything missing, fresh, working, or waiting is not stalled.
    """
    task = data.get("current_task")
    if not isinstance(task, str) or not task.strip():
        return None
    state = str(data.get("state") or "").lower()
    if state not in _STALL_IDLE_STATES:
        return None
    changed = data.get("state_changed_at")
    if not isinstance(changed, (int, float)) or changed <= 0:
        return None
    if now is None:
        now = time.time()
    idle_for = now - changed
    if idle_for <= threshold:
        return None
    return f"stalled (idle {int(idle_for // 60)}m with open task)"


def _shared_socket_dirs() -> List[Path]:
    """Private POSIX socket directories that may contain shared presence."""
    if os.name == "nt":
        return []

    root = socket_dir_root()

    def owned_private_directory(path: Path) -> bool:
        try:
            info = path.lstat()
        except OSError:
            return False
        return (
            stat.S_ISDIR(info.st_mode)
            and info.st_uid == os.getuid()
            and not stat.S_IMODE(info.st_mode) & 0o077
        )

    if not owned_private_directory(root):
        return []

    directories = [root]
    try:
        children = sorted(root.iterdir(), key=lambda item: item.name)
    except OSError:
        return directories
    for child in children:
        if re.fullmatch(r"[0-9a-f]{12}", child.name) and owned_private_directory(child):
            directories.append(child)
    return directories


def _logical_shared_hub_dir(
    presence_dir: Path, data: dict, config_dir: Path
) -> Path:
    """Return the HOME-backed logical hub path for a shared presence record."""
    if presence_dir == socket_dir_root():
        return config_dir / "hub"

    project = data.get("project")
    if not isinstance(project, str) or not project:
        return presence_dir

    try:
        from kollabor_config.config_utils import get_project_data_dir_candidates
        from kollabor_config.hub_paths import hub_project_socket_key

        project_path = Path(project)
        if hub_project_socket_key(project_path) != presence_dir.name:
            return presence_dir
        return get_project_data_dir_candidates(project_path, create_new=False)[0] / "hub"
    except (OSError, RuntimeError, TypeError, ValueError):
        return presence_dir


def live_agents_on_machine() -> List[tuple[Path, dict]]:
    """``(hub_dir, presence record)`` for every live agent on this machine.

    Searches shared POSIX socket directories and this HOME's legacy project
    and global dirs, so callers outside an agent's project still find it.
    Read-only: no directory is created. A record counts only while its pid is
    alive and its endpoint exists and is a suitable local IPC endpoint.
    """
    from kollabor_config.config_utils import get_config_directory
    from kollabor_config.local_ipc import is_local_endpoint

    base = get_config_directory()
    shared_dirs = _shared_socket_dirs()
    shared_dir_set = set(shared_dirs)
    sources = [(directory, directory) for directory in shared_dirs]
    sources.extend(
        (hub_dir / "presence", hub_dir)
        for hub_dir in [base / "hub", *sorted((base / "projects").glob("*/hub"))]
    )
    found: List[tuple[Path, dict]] = []
    for presence_dir, hub_dir in sources:
        try:
            presence_files = presence_dir.glob("*.json")
            for pf in presence_files:
                try:
                    data = json.loads(pf.read_text())
                    sock = Path(data.get("socket_path") or "")
                    live = sock.is_absolute() and is_local_endpoint(sock)
                    if live and pid_alive(data.get("pid", 0)):
                        reported_hub_dir = (
                            _logical_shared_hub_dir(presence_dir, data, base)
                            if presence_dir in shared_dir_set
                            else hub_dir
                        )
                        found.append((reported_hub_dir, data))
                except Exception:
                    continue
        except OSError:
            continue
    return found


def find_live_socket(identity: str) -> Optional[str]:
    """Socket path of the newest live agent named ``identity`` on this machine
    (any project; see live_agents_on_machine); the newest ``started_at`` wins."""
    best: Optional[tuple[float, str]] = None
    for _hub_dir, data in live_agents_on_machine():
        if data.get("identity") != identity:
            continue
        try:
            started = float(data.get("started_at") or 0)
        except (TypeError, ValueError):
            continue
        if best is None or started > best[0]:
            best = (started, data["socket_path"])
    return best[1] if best else None


def _atomic_write(path: Path, data: dict) -> None:
    """Write JSON atomically while serialized with cleanup for this agent."""
    try:
        with _presence_file_lock(path):
            _atomic_write_unlocked(path, data)
    except Exception as e:
        logger.error(f"Presence write failed for {path}: {e}")


def _presence_file_lock(path: Path):
    """Lock the stable sidecar associated with a replaceable presence row."""
    return locked_file(path.with_suffix(".lock"), private=True)


def _atomic_write_unlocked(path: Path, data: dict) -> None:
    """Write JSON atomically; caller holds ``_presence_file_lock(path)``."""
    tmp_name = ""
    try:
        # A fixed ``.tmp`` path lets concurrent heartbeats unlink each
        # other's temporary file.  Create a per-writer file in the same
        # directory so os.replace remains atomic on the target filesystem.
        fd, tmp_name = tempfile.mkstemp(
            prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
        )
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_name, path)
        tmp_name = ""
    except Exception as e:
        logger.error(f"Atomic write failed for {path}: {e}")
        if tmp_name:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass


class PresenceManager:
    """Manages this agent's presence file and discovers other agents."""

    def __init__(self, identity: "AgentRuntime"):
        self.identity = identity
        self._presence_dir = get_presence_dir()
        self._presence_file = self._presence_dir / f"{identity.agent_id}.json"
        # Cached roster -- updated by discover_agents_async() in the
        # heartbeat loop.  Sync callers read from cache to avoid
        # blocking the event loop with socket checks.
        self._cached_agents: List[AgentRuntime] = []
        self._cache_time: float = 0.0

    def publish(self) -> None:
        """Write/update this agent's presence file."""
        self.identity.last_heartbeat = time.time()
        _atomic_write(self._presence_file, self.identity.to_presence_dict())

    def heartbeat(self) -> None:
        """Update heartbeat timestamp."""
        self.identity.last_heartbeat = time.time()
        _atomic_write(self._presence_file, self.identity.to_presence_dict())

    def remove(self) -> None:
        """Remove this agent's presence file (graceful shutdown)."""
        try:
            with _presence_file_lock(self._presence_file):
                self._presence_file.unlink(missing_ok=True)
            logger.info(
                f"Removed presence file for {self.identity.identity}"
            )  # external attr
        except Exception as e:
            logger.error(f"Failed to remove presence: {e}")

    def _mesh_peers(
        self, agents: List[AgentRuntime], include_solo: bool
    ) -> List[AgentRuntime]:
        """Drop solo agents: they are present for their host, not the mesh.

        A solo agent sees no peers at all. ``include_solo`` is for identity
        claims, which must still see every live holder of a name.
        """
        if include_solo:
            return agents
        if getattr(self.identity, "solo", False) is True:
            return []
        return [a for a in agents if not a.solo]

    def discover_agents(
        self,
        include_self: bool = False,
        include_solo: bool = False,
        include_busy: bool = False,
    ) -> List[AgentRuntime]:
        """Scan presence directory for live agents.

        Validates PID liveness AND socket connectivity.
        Both must pass - a live pid with a dead socket is not a peer, and its
        files go only once the owner is provably gone (see _owner_gone).
        ``include_busy`` also lists a live pid whose socket does not answer
        yet (stuck on a long turn): identity claims must see it as the holder.
        """
        agents = []
        for f in _presence_files(self._presence_dir):
            if not include_self and f.stem == self.identity.agent_id:
                continue
            try:
                with open(f) as fh:
                    data = json.load(fh)
                agent = AgentRuntime.from_presence_dict(data)

                if not agent.is_alive():
                    logger.info(f"Cleaning dead agent: {f.stem} (pid {agent.pid})")
                    self.cleanup_agent(agent)
                    continue

                # Trust fresh heartbeats -- skip expensive socket check.
                # Only verify socket when heartbeat is stale (agent may
                # have crashed without removing presence).
                heartbeat_age = time.time() - (agent.last_heartbeat or 0)
                if heartbeat_age < 15:
                    agents.append(agent)
                    continue

                # Stale heartbeat -- verify socket is actually responding
                if agent.socket_path and not self._socket_responds(agent.socket_path):
                    if not _owner_gone(agent):
                        # busy or stuck: not a peer right now, its files stay
                        if include_busy:
                            agents.append(agent)
                        continue
                    logger.info(
                        f"Cleaning stale agent: {f.stem} (owner gone, socket dead)"
                    )
                    self.cleanup_agent(agent)
                    continue

                agents.append(agent)
            except (json.JSONDecodeError, Exception) as e:
                logger.debug(f"Bad presence file {f}: {e}")
        return self._mesh_peers(agents, include_solo)

    async def discover_agents_async(
        self, include_self: bool = False, include_solo: bool = False
    ) -> List[AgentRuntime]:
        """Async version of discover_agents.

        Uses non-blocking socket checks so the event loop stays
        responsive.  Updates the internal cache so sync callers
        (prompt renderer, status widgets) get fresh data for free.
        """
        agents: List[AgentRuntime] = []
        for f in _presence_files(self._presence_dir):
            if not include_self and f.stem == self.identity.agent_id:
                continue
            try:
                with open(f) as fh:
                    data = json.load(fh)
                agent = AgentRuntime.from_presence_dict(data)

                if not agent.is_alive():
                    logger.info(f"Cleaning dead agent: {f.stem} (pid {agent.pid})")
                    self.cleanup_agent(agent)
                    continue

                # Trust fresh heartbeats
                heartbeat_age = time.time() - (agent.last_heartbeat or 0)
                if heartbeat_age < 15:
                    agents.append(agent)
                    continue

                # Stale heartbeat -- async socket check (non-blocking)
                if agent.socket_path:
                    alive = await self._socket_responds_async(agent.socket_path)
                    if not alive and not _owner_gone(agent):
                        continue  # busy or stuck: not a peer right now, its files stay
                    if not alive:
                        logger.info(
                            f"Cleaning stale agent: {f.stem} "
                            f"(owner gone, socket dead)"
                        )
                        self.cleanup_agent(agent)
                        continue

                agents.append(agent)
            except (json.JSONDecodeError, Exception) as e:
                logger.debug(f"Bad presence file {f}: {e}")

        # The cache feeds the roster, so it always holds the mesh view.
        peers = self._mesh_peers(agents, include_solo=False)
        self._cached_agents = peers
        self._cache_time = time.time()
        return agents if include_solo else peers

    def get_cached_agents(self) -> List[AgentRuntime]:
        """Return the last-known agent list without any I/O.

        Safe to call from sync contexts (prompt renderer, status
        widgets).  Returns empty list until the first async
        discover completes.
        """
        return list(self._cached_agents)

    @staticmethod
    async def _socket_responds_async(socket_path: str, timeout: float = 1.0) -> bool:
        """Non-blocking socket liveness check."""
        from kollabor_config import local_ipc

        try:
            _, writer = await asyncio.wait_for(
                local_ipc.connect(socket_path),
                timeout=timeout,
            )
            writer.close()
            await writer.wait_closed()
            return True
        except Exception:
            return False

    def scan_all_presence(self, include_self: bool = False) -> List[AgentRuntime]:
        """Read this project's presence files without cleaning up dead ones."""
        agents = []
        for f in _presence_files(self._presence_dir):
            if not include_self and f.stem == self.identity.agent_id:
                continue
            try:
                with open(f) as fh:
                    data = json.load(fh)
                agents.append(AgentRuntime.from_presence_dict(data))
            except Exception as e:
                logger.debug(f"Bad presence file {f}: {e}")
        return agents

    def scan_machine_presence(self, include_self: bool = False) -> List[AgentRuntime]:
        """Read machine-wide presence without cleaning up dead records.

        Stop-all filters these candidates by locally owned process generation.
        """
        agents: Dict[str, AgentRuntime] = {}
        timestamps: Dict[str, float] = {}
        for presence_dir in all_presence_dirs(extra_dirs=[self._presence_dir]):
            for f in presence_dir.glob("*.json"):
                if not include_self and f.stem == self.identity.agent_id:
                    continue
                try:
                    with open(f) as fh:
                        data = json.load(fh)
                    agent_id = str(data.get("agent_id") or f.stem)
                    if not include_self and agent_id == self.identity.agent_id:
                        continue
                    timestamp = 0.0
                    for field in ("last_heartbeat", "started_at"):
                        try:
                            timestamp = max(timestamp, float(data.get(field) or 0))
                        except (TypeError, ValueError):
                            continue
                    if agent_id not in agents or timestamp > timestamps[agent_id]:
                        agents[agent_id] = AgentRuntime.from_presence_dict(data)
                        timestamps[agent_id] = timestamp
                except Exception as e:
                    logger.debug(f"Bad presence file {f}: {e}")
        return list(agents.values())

    @staticmethod
    def _socket_responds(socket_path: str) -> bool:
        """Quick synchronous check if a socket file exists and is connectable."""
        import socket as sock_mod

        from kollabor_config import local_ipc

        if not Path(socket_path).exists():
            return False
        try:
            s = local_ipc.connect_blocking(socket_path, 1.0)
        except (ConnectionRefusedError, OSError, sock_mod.timeout):
            return False
        s.close()
        return True

    def cleanup_agent(self, agent: "AgentRuntime") -> bool:
        """Remove a stopped agent's presence row; True when safe to clean.

        Only ``agent``'s own generation goes, and only once its process is gone
        (#1408): while the pid still runs as that agent nothing is removed, so a
        live agent never drops out of discovery, and a row on disk that now
        names another pid or start (a newer agent under the same id) keeps its
        file and socket.
        """
        if agent.pid and not _owner_gone(agent):
            return False
        preserve = False
        paths = [
            directory / f"{agent.agent_id}.json"
            for directory in _presence_directories(self._presence_dir)
        ]
        # Writers use the same stable lock before replacing the row. Hold all
        # matching locations through row validation and deletion so a new
        # generation cannot take the pathname between those operations.
        try:
            with ExitStack() as locks:
                for path in sorted(paths, key=str):
                    locks.enter_context(_presence_file_lock(path))
                for path in paths:
                    try:
                        row = json.loads(path.read_text())
                    except FileNotFoundError:
                        continue
                    except (OSError, ValueError):
                        preserve = True
                        continue
                    if (
                        not isinstance(row, dict)
                        or row.get("pid") != agent.pid
                        or "started_at" not in row
                        or agent.started_at is None
                        or row["started_at"] != agent.started_at
                    ):
                        preserve = True
                        continue
                    path.unlink(missing_ok=True)
        except OSError:
            return False

        # Socket paths are shared by agent id and can be bound before a
        # replacement publishes its row. Without a socket-generation token,
        # unlinking one here could remove that replacement's live socket.
        return not preserve

    def get_agent_by_identity(self, identity: str) -> Optional[AgentRuntime]:
        """Find an agent by its identity."""
        for agent in self.discover_agents():
            if agent.identity == identity:  # external attr
                return agent
        return None

    def get_project_agents(self, project: Optional[str] = None) -> List[AgentRuntime]:
        """Get all agents working in the same project directory."""
        project = project or self.identity.project
        return [a for a in self.discover_agents() if a.project == project]

    def startup_scan(self) -> int:
        """Eagerly scan and prune dead presence files on startup.

        Called once before the heartbeat loop starts.  Reuses the
        same pid/socket liveness checks as discover_agents but does
        NOT add survivors to any list — it's purely cleanup.

        Returns count of dead presence files removed.
        """
        removed = 0
        for f in _presence_files(self._presence_dir):
            try:
                with open(f) as fh:
                    data = json.load(fh)
                agent = AgentRuntime.from_presence_dict(data)

                if not agent.is_alive():
                    logger.info(
                        f"Startup cleanup: dead agent {f.stem} (pid {agent.pid})"
                    )
                    if self.cleanup_agent(agent):
                        removed += 1
                    continue

                # A silent socket does not make an owner gone (#575): only a
                # provably gone owner (see _owner_gone) loses its files.
                if agent.socket_path and _owner_gone(agent):
                    if not self._socket_responds(agent.socket_path):
                        logger.info(
                            f"Startup cleanup: stale agent {f.stem} "
                            f"(owner gone, socket dead)"
                        )
                        if self.cleanup_agent(agent):
                            removed += 1
            except (json.JSONDecodeError, Exception) as e:
                logger.debug(f"Bad presence file during startup scan {f}: {e}")

        if removed:
            logger.info(f"Startup scan removed {removed} dead presence file(s)")
        return removed

    @staticmethod
    def cleanup_stale_sockets() -> int:
        """Remove socket files that have no matching presence file.

        Called on startup to clear orphans left by ungraceful deaths.
        Skips sockets younger than 10s to avoid racing with agents
        that are still writing their presence file.
        Returns count of sockets removed.
        """
        socket_dir = get_socket_dir()
        presence_dir = get_presence_dir()

        # Build set of socket paths referenced by live presence files.
        # Sockets can be named by agent_id OR identity, so we must
        # read the actual socket_path field from each presence file.
        live_socket_names: set[str] = set()
        for pf in _presence_files(presence_dir):
            try:
                with open(pf) as fh:
                    data = json.load(fh)
                sp = data.get("socket_path", "")
                if sp:
                    live_socket_names.add(Path(sp).name)
            except Exception:
                pass
            # Also keep the agent_id stem as a fallback for old-style names
            live_socket_names.add(f"{pf.stem}.sock")

        now = time.time()
        removed = 0
        for sock in socket_dir.glob("*.sock"):
            if sock.name in live_socket_names:
                continue
            # Skip very recent sockets -- agent may still be starting
            try:
                age = now - sock.stat().st_mtime
                if age < 10:
                    continue
            except OSError:
                continue
            # A socket that answers belongs to a live agent this process just
            # cannot see (another HOME, so another presence dir, shares this
            # folder). Unlinking it cuts that agent off from every new client.
            if PresenceManager._socket_responds(str(sock)):
                continue
            try:
                sock.unlink(missing_ok=True)
                removed += 1
            except Exception:
                pass
        if removed:
            logger.info(f"Cleaned {removed} orphan socket(s)")
        return removed

    def get_roster_summary(self) -> List[Dict]:
        """Get a summary of all agents for system prompt injection.

        Uses cached agents to avoid blocking on socket checks.
        Cache is refreshed by discover_agents_async in heartbeat loop.
        """
        agents = self._cached_agents if self._cached_agents else self.discover_agents()
        return [
            {
                "identity": a.identity,  # external attr
                "agent_name": getattr(a, "agent_name", "") or a.identity,
                "state": a.state,
                "project": a.project,
                "current_task": a.current_task,
                "is_coordinator": a.is_coordinator,
            }
            for a in agents
        ]


async def wait_until_socket_answers(
    socket_path: str,
    timeout: float = 30.0,
    interval: float = 0.25,
) -> bool:
    """Wait until the local IPC endpoint at ``socket_path`` answers a connect.

    Binding a listener is not serving: a busy startup loop can delay the first
    handshake seconds past bind-return (windows-smoke ConnectionRefused against
    an already-bound path, #692). Presence must advertise only sockets that
    answer, so the hub plugin gates its presence publish on this probe.
    POSIX: a unix connect proves the listener; Windows: local_ipc.connect
    performs the full HMAC handshake. The probe is awaited, never run inline
    on this loop: the answering server lives on this same loop, and a probe
    that blocks the loop starves it of the turns needed to answer, so the
    handshake can only ever time out (#692 rework). Returns False when the
    deadline passes without an answer.
    """
    deadline = time.monotonic() + timeout
    while True:
        if await PresenceManager._socket_responds_async(socket_path):
            return True
        if time.monotonic() >= deadline:
            return False
        await asyncio.sleep(interval)
