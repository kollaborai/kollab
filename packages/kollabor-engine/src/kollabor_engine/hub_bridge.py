"""Bridge service connecting kollabor-engine to the hub mesh.

Reads agent presence from disk and queries agent unix sockets
to expose hub state through the engine REST API.

Presence and agent endpoints share the platform socket root, scoped by
project hash on POSIX. Windows keeps presence in the user's project state dir.
"""

import asyncio
import glob as _glob
import json
import logging
import os
import re
import stat
import subprocess
import time
from functools import lru_cache
from pathlib import Path
from typing import Any, AsyncIterator, Collection, Dict, Iterable, List, Optional, Sequence, Tuple

from kollabor_ai.session_naming import session_display_name
from kollabor_config.config_utils import (
    get_config_directory_candidates,
    get_project_data_dir_candidates,
)
from kollabor_config.hub_paths import hub_project_socket_key, hub_socket_root

logger = logging.getLogger(__name__)

STALE_THRESHOLD_SECONDS = 60
WAITER_FALLBACK = "Network halted by another machine. Resume needs a person on two machines: Settings → Network."


def waiter_line(socket_path: Path) -> str:
    """What a halt waiter's status socket says, e.g. "Network halted by mac. Resume needs ..."."""
    from kollabor_config import local_ipc

    try:
        with local_ipc.connect_blocking(socket_path, 1.0) as sock:
            sock.sendall(b'{"action": "get_status"}\n')
            reply = json.loads(sock.makefile("rb").readline(65536) or b"{}")
        line = reply.get("halted") if isinstance(reply, dict) else None
        return line if isinstance(line, str) and line else WAITER_FALLBACK
    except (OSError, ValueError):
        return WAITER_FALLBACK
CACHE_TTL_SECONDS = 5


def _pid_alive(pid: Any) -> bool:
    """False only for a pid that is known and gone.

    A daemon that crashes or is killed leaves its presence file (and a fresh
    heartbeat) behind for up to STALE_THRESHOLD_SECONDS.
    """
    try:
        pid = int(pid or 0)
    except (TypeError, ValueError):
        return True
    if pid <= 0:
        return True
    if os.name == "nt":  # os.kill(pid, 0) sends Ctrl+C there (#268)
        from kollabor_config import proc_ctl

        return proc_ctl.pid_alive(pid)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


@lru_cache(maxsize=16)
def _resolve_project_root(override: str, cwd: str) -> Path:
    """Resolve a project root once for each runtime project context."""
    if override:
        return Path(override).expanduser().resolve()
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            capture_output=True, text=True, timeout=2.0, check=False,
        )
        if result.returncode == 0 and result.stdout.strip():
            return Path(result.stdout.strip()).resolve()
    except Exception:
        pass
    return Path(cwd).resolve()


def _current_project_root() -> Path:
    """Resolve the workspace root using Hub's project-scope precedence."""
    return _resolve_project_root(
        os.environ.get("KOLLAB_PROJECT_ROOT", "").strip(), os.getcwd()
    )


def _project_scoped() -> bool:
    raw = os.environ.get("KOLLAB_HUB_PROJECT_SCOPED")
    return raw is None or raw == "" or raw.lower() in {"1", "true", "yes", "on"}


def _private_runtime_directory(path: Path) -> bool:
    """Reject unowned, permissive, and symlinked shared runtime directories."""
    try:
        info = path.lstat()
    except OSError:
        return False
    return (
        stat.S_ISDIR(info.st_mode)
        and info.st_uid == os.getuid()
        and not stat.S_IMODE(info.st_mode) & 0o077
    )


def _current_project_presence_dir(project_root: Path) -> Optional[Path]:
    """Return the current shared POSIX or per-user Windows presence dir."""
    if os.name != "nt":
        root = hub_socket_root()
        if not _private_runtime_directory(root):
            return None
        directory = root / hub_project_socket_key(project_root) if _project_scoped() else root
        return directory if _private_runtime_directory(directory) else None

    for project_dir in get_project_data_dir_candidates(project_root):
        directory = project_dir / "hub" / "presence"
        if directory.is_dir():
            return directory
    return None


def _legacy_current_project_presence_dir(project_root: Path) -> Optional[Path]:
    """Return current HOME's pre-shared-root records, when still present."""
    for project_dir in get_project_data_dir_candidates(project_root, create_new=False):
        directory = project_dir / "hub" / "presence"
        if directory.is_dir():
            return directory
    return None


def _find_presence_dirs() -> List[Path]:
    """Find presence directories with current-project records first.

    POSIX runtime files are read from the HOME-independent socket root. The
    process's HOME tree remains a migration fallback for same-user agents that
    were already running before the shared location was introduced.
    """
    dirs: List[Path] = []
    project_root = _current_project_root()

    current = _current_project_presence_dir(project_root)
    if current is not None:
        dirs.append(current)

    legacy_current = _legacy_current_project_presence_dir(project_root)
    if legacy_current is not None and legacy_current not in dirs:
        dirs.append(legacy_current)

    if os.name != "nt":
        socket_root = hub_socket_root()
        if _private_runtime_directory(socket_root):
            try:
                children = sorted(socket_root.iterdir(), key=lambda item: item.name)
            except OSError:
                children = []
            for directory in children:
                if (
                    re.fullmatch(r"[0-9a-f]{12}", directory.name)
                    and _private_runtime_directory(directory)
                    and directory not in dirs
                ):
                    dirs.append(directory)
            if socket_root not in dirs:
                dirs.append(socket_root)

    # Legacy project-scoped dirs (skip paths already added above).
    for config_dir in get_config_directory_candidates():
        pattern = str(config_dir / "projects" / "*" / "hub" / "presence")
        for value in sorted(_glob.glob(pattern)):
            directory = Path(value)
            if directory.is_dir() and directory not in dirs:
                dirs.append(directory)

    # Legacy global fallback.
    for config_dir in get_config_directory_candidates():
        directory = config_dir / "hub" / "presence"
        if directory.is_dir() and directory not in dirs:
            dirs.append(directory)

    return dirs

class HubBridge:
    """Reads hub presence + queries agent sockets on demand."""

    def __init__(self) -> None:
        self._cache: Optional[List[Dict[str, Any]]] = None
        self._cache_ts: float = 0.0

    def _read_presence_files(self) -> List[Dict[str, Any]]:
        """Read all presence files across all project-scoped dirs, filter stale agents."""
        now = time.time()
        agents: List[Dict[str, Any]] = []
        seen: set = set()

        for presence_dir in _find_presence_dirs():
            for f in sorted(presence_dir.glob("*.json")):
                try:
                    data = json.loads(f.read_text())
                    agent_id = data.get("agent_id", f.stem)
                    if agent_id in seen:
                        continue
                    heartbeat = data.get("last_heartbeat", 0)
                    # A halt waiter writes its record once and never beats; its pid is the liveness.
                    if data.get("state") != "halted" and now - heartbeat > STALE_THRESHOLD_SECONDS:
                        continue
                    if not _pid_alive(data.get("pid")):
                        continue
                    seen.add(agent_id)
                    data["alive"] = True
                    agents.append(data)
                except (json.JSONDecodeError, OSError) as e:
                    logger.debug(f"Skipping presence file {f.name}: {e}")

        return agents

    def get_agents(self, use_cache: bool = True) -> List[Dict[str, Any]]:
        """Return list of active agents from presence files.

        Results are cached for CACHE_TTL_SECONDS to avoid disk thrash.
        """
        now = time.time()
        if use_cache and self._cache is not None and (now - self._cache_ts) < CACHE_TTL_SECONDS:
            return self._cache

        agents = self._read_presence_files()
        self._cache = agents
        self._cache_ts = now
        return agents

    def get_agent(
        self, agent_id: str, use_cache: bool = True
    ) -> Optional[Dict[str, Any]]:
        """Return a single agent's presence data. An empty cached list answers only a list, not a lookup."""
        for agent in self.get_agents(use_cache=use_cache and bool(self._cache)):
            if agent.get("agent_id") == agent_id:
                return agent
        return None

    def _fresh_agent(self, agent_id: str) -> Optional[Dict[str, Any]]:
        """This agent's record read from disk now, leaving the cached roster alone.

        A fresh roster in the cache would let the next lookup by name find another
        folder's namesake before the cache would have expired (#556).
        """
        for agent in self._read_presence_files():
            if agent.get("agent_id") == agent_id:
                return agent
        return None

    def discover_sessions(self, use_cache: bool = True) -> List[Dict[str, Any]]:
        """Return every live agent on this computer that has an attach socket.

        Terminal sessions, detached daemons and other engines' daemons alike:
        the engine opens one on first use (``EngineSession.adopt``). Presence
        is the discovery contract: only fresh entries with a usable socket are
        exposed. ``session_id`` is the presence agent id, because gem names
        repeat across folders (a koordinator per project).
        """
        sessions: List[Dict[str, Any]] = []
        for agent in self.get_agents(use_cache=use_cache):
            socket_path = self._socket_path_for_agent(agent)
            if not socket_path or not socket_path.exists():
                continue
            identity = str(agent.get("identity") or agent.get("agent_id") or "")
            if not identity:
                continue
            # The conversation its terminal shows ("session: nexus-drift"); the
            # web UI drops the log's timestamp prefix.
            log_name = Path(str(agent.get("session_log") or "")).stem
            tags = agent.get("tags") or {}
            sessions.append({
                "harness": tags.get("harness", ""),
                "provider": tags.get("provider", ""),
                # What the agent publishes, so a row reads the same before the
                # engine opens it as after (EngineSession.to_dict).
                "profile": str(agent.get("profile_name") or ""),
                "model": str(tags.get("model") or ""),
                "acp_waiting": bool(tags.get("acp_waiting", False)),
                "session_id": str(agent.get("agent_id") or identity),
                "name": log_name or session_display_name(identity),
                "identity": identity,
                "agent": agent.get("agent_name") or agent.get("name") or "default",
                "workspace": agent.get("project") or "",
                "daemon_pid": int(agent.get("pid") or 0),
                "socket_path": str(socket_path),
                "session_log": agent.get("session_log") or "",
                "created_at": agent.get("started_at") or 0,
                "active": True,
                "discovered": True,
                "external": True,
                "source": "hub_presence",
            })
            if agent.get("state") == "halted":
                # A halt waiter: no model, its socket only answers status (halt_runtime._StatusSocket).
                sessions[-1]["halted"] = waiter_line(socket_path)
        return sessions

    def get_agent_by_identity(
        self, identity: str, use_cache: bool = True, project: Optional[str] = None
    ) -> Optional[Dict[str, Any]]:
        """Return a single agent's presence data by identity (e.g. 'koordinator').

        Pass use_cache=False when polling for an agent that is expected to
        appear: the cached list is a snapshot from up to CACHE_TTL_SECONDS ago
        and will never contain an agent that started after it was taken.
        Gem names repeat across folders (a koordinator per project): pass
        ``project`` to match only the agent running in that folder.
        """
        folder = os.path.realpath(project) if project else None
        for agent in self.get_agents(use_cache=use_cache and bool(self._cache)):
            if agent.get("identity") != identity:
                continue
            if folder and os.path.realpath(str(agent.get("project") or "")) != folder:
                continue
            return agent
        return None

    def _socket_path_for_agent(self, agent_data: Dict[str, Any]) -> Optional[Path]:
        """Return the socket path an agent published in its presence record.

        None until its socket server is up: its first record, written when it
        picks its identity (#38), has none. A socket found by its name could
        be a same-named agent's in another folder (#555).
        """
        sp = agent_data.get("socket_path")
        return Path(sp) if sp else None

    async def query_socket(
        self,
        agent_id: str,
        action: str,
        payload: Optional[Dict[str, Any]] = None,
        timeout: float = 5.0,
    ) -> Optional[Dict[str, Any]]:
        """Send a JSON action to an agent's unix socket and read response.

        Resolves socket path from presence data (uses the socket_path field
        written by the agent, which is identity-named, not agent_id-named).
        Returns parsed response dict, or None on any failure.
        """
        # The cached roster can predate the agent or its socket (an agent's first record has none, #555),
        # and it can outlive the agent: a successor with the same identity binds the same identity-named
        # socket path, even with the same pid when the process re-execs in place (#566). The agent id is
        # per process image, so only a fresh read tells whether this id still holds the socket.
        agent_data = await asyncio.to_thread(self._fresh_agent, agent_id)
        sock_path = self._socket_path_for_agent(agent_data) if agent_data is not None else None
        if agent_data is None:
            logger.debug(f"No presence data for agent {agent_id}")
            return None
        if sock_path is None or not await asyncio.to_thread(sock_path.exists):
            logger.debug(f"Socket not found for {agent_id}: {sock_path}")
            return None

        return await self._query_socket_path(str(sock_path), action, payload, timeout, agent_id)

    async def query_socket_by_identity(
        self,
        identity: str,
        action: str,
        payload: Optional[Dict[str, Any]] = None,
        timeout: float = 5.0,
    ) -> Optional[Dict[str, Any]]:
        """Send a JSON action to an agent identified by its identity string."""
        # A cached record can predate its socket: an agent's first record has none (#555). It is read
        # again by its own id, and a name the cache lacks is refused: a name repeats across folders,
        # so a fresh lookup by name could find another folder's agent (#556).
        agent_data = await asyncio.to_thread(self.get_agent_by_identity, identity)
        if agent_data is None:
            logger.debug(f"No presence data for identity {identity}")
            return None
        sock_path = self._socket_path_for_agent(agent_data)
        if sock_path is None or not await asyncio.to_thread(sock_path.exists):
            agent_data = await asyncio.to_thread(
                self._fresh_agent, str(agent_data.get("agent_id") or "")
            )
            sock_path = self._socket_path_for_agent(agent_data) if agent_data is not None else None
        if sock_path is None or not await asyncio.to_thread(sock_path.exists):
            logger.debug(f"Socket not found for identity {identity}: {sock_path}")
            return None

        return await self._query_socket_path(str(sock_path), action, payload, timeout, identity)

    async def _query_socket_path(
        self,
        sock_path: str,
        action: str,
        payload: Optional[Dict[str, Any]],
        timeout: float,
        label: str,
    ) -> Optional[Dict[str, Any]]:
        """Low-level: open socket, write action, read response."""
        msg = {"action": action}
        if payload:
            msg.update(payload)

        try:
            if os.name == "nt":  # an endpoint file naming a loopback port (#268)
                from kollabor_config import local_ipc

                opening = local_ipc.connect(sock_path)
            else:
                opening = asyncio.open_unix_connection(sock_path)
            reader, writer = await asyncio.wait_for(opening, timeout=timeout)
            try:
                writer.write((json.dumps(msg) + "\n").encode())
                await writer.drain()

                raw = await asyncio.wait_for(reader.readline(), timeout=timeout)
                if not raw:
                    return None

                result: dict[str, Any] = json.loads(raw.decode().strip())
                return result
            finally:
                writer.close()
                await writer.wait_closed()

        except (ConnectionRefusedError, FileNotFoundError):
            logger.debug(f"Agent {label} socket not accepting connections")
            return None
        except asyncio.TimeoutError:
            logger.debug(f"Agent {label} socket query timed out")
            return None
        except Exception as e:
            logger.warning(f"Socket query failed for {label}: {e}")
            return None

    async def get_agent_capture(
        self,
        agent_id: str,
        *,
        capture_format: str = "json",
        lines: int = 100,
        max_chars: Optional[int] = None,
        cursor: Any = None,
    ) -> Optional[Dict[str, Any]]:
        """Fetch an opt-in normalized capture envelope."""
        return await self.query_socket(
            agent_id,
            "get_output",
            {
                "lines": lines,
                "format": capture_format,
                **({"max_chars": max_chars} if max_chars is not None else {}),
                **({"cursor": cursor} if cursor is not None else {}),
            },
        )

    async def get_agent_output(self, agent_id: str, lines: int = 100) -> Optional[str]:
        """Fetch recent output from an agent via get_output socket action."""
        resp = await self.query_socket(agent_id, "get_output", {"lines": lines})
        if resp and resp.get("type") == "output":
            # The socket replies {"type": "output", "lines": [...]} (messenger.py).
            return "\n".join(str(line) for line in resp.get("lines") or [])
        return None

    async def get_agent_status(self, agent_id: str) -> Optional[Dict[str, Any]]:
        """Fetch current status from an agent via get_status socket action."""
        resp = await self.query_socket(agent_id, "get_status")
        if resp:
            return resp
        return None

    async def send_message(
        self,
        target_agent_id: str,
        content: str,
        from_identity: str = "api",
    ) -> bool:
        """Send a message to an agent via its unix socket.

        Sets the 'to' field to the agent's identity so TRIGGER_LLM_CONTINUE fires.
        Returns True if ack received, False otherwise.
        """
        import time as _time
        import uuid

        # The recipient wakes for a message to its identity: find its record as query_socket does (#556).
        agent_data = await asyncio.to_thread(
            lambda: self.get_agent(target_agent_id)
            or self._fresh_agent(target_agent_id)
        )
        target_identity = agent_data.get("identity", target_agent_id) if agent_data else target_agent_id

        resp = await self.query_socket(
            target_agent_id,
            "message",
            {
                "id": uuid.uuid4().hex,
                "content": content,
                "from_identity": from_identity,
                "to": target_identity,
                "timestamp": _time.time(),
            },
        )
        return resp is not None and resp.get("type") == "ack"

    async def send_message_to_identity(
        self,
        identity: str,
        content: str,
        from_identity: str = "api",
    ) -> bool:
        """Send a message to an agent by identity string (e.g. 'koordinator').

        Sets the 'to' field correctly so TRIGGER_LLM_CONTINUE fires.
        Returns True if ack received, False otherwise.
        """
        import time as _time
        import uuid

        resp = await self.query_socket_by_identity(
            identity,
            "message",
            {
                "id": uuid.uuid4().hex,
                "content": content,
                "from_identity": from_identity,
                "to": identity,
                "timestamp": _time.time(),
            },
        )
        return resp is not None and resp.get("type") == "ack"

    async def ping_agent(self, agent_id: str) -> bool:
        """Ping an agent socket to verify liveness."""
        resp = await self.query_socket(agent_id, "ping")
        return resp is not None and resp.get("type") == "pong"

    async def ping_agent_by_identity(self, identity: str) -> bool:
        """Ping an agent by identity string."""
        resp = await self.query_socket_by_identity(identity, "ping")
        return resp is not None and resp.get("type") == "pong"

    def invalidate_cache(self) -> None:
        """Force next get_agents() call to re-read disk."""
        self._cache = None
        self._cache_ts = 0.0


def off_the_network(chats: Iterable[Any]) -> set[Any]:
    """What network_daemons skips: a solo chat is off the mesh, an agent on another computer answers for that one."""
    return {
        key
        for chat in chats
        if getattr(chat, "solo", False) or getattr(chat, "device", "")
        for key in (chat.session_id, getattr(getattr(chat, "daemon", None), "pid", 0))
        if key
    }


async def network_daemons(
    skip: Collection[Any] = (),
    sessions: Optional[Sequence[Dict[str, Any]]] = None,
) -> AsyncIterator[Tuple[Dict[str, Any], Dict[str, Any]]]:
    """Local daemons on a network, each with its ``network_status`` answer.

    Every live agent on this computer but the ones ``skip`` names (session ids
    and pids) is asked over its hub socket, read-only (``kollab --hub status``
    asks the same). All are asked at once, so a busy agent costs its timeout
    once rather than once per agent after it, and the answers come in order,
    this engine's folder first; a caller that stops early cancels the asks
    still out. A daemon on no network is passed.
    """
    from plugins.hub.messenger import AgentMessenger

    home = await asyncio.to_thread(lambda: os.path.realpath(os.getcwd()))
    discovered = (
        list(sessions)
        if sessions is not None
        else await asyncio.to_thread(HubBridge().discover_sessions, use_cache=False)
    )
    rows = [
        row
        for row in discovered
        if row.get("session_id") not in skip and row.get("daemon_pid") not in skip
    ]
    async def workspace_root(row: Dict[str, Any]) -> Optional[str]:
        workspace = row.get("workspace")
        if not workspace:
            return None
        return await asyncio.to_thread(os.path.realpath, workspace)

    roots = await asyncio.gather(*(workspace_root(row) for row in rows))
    rows = [
        row
        for _root, row in sorted(
            zip(roots, rows), key=lambda pair: pair[0] != home
        )
    ]
    asks = [
        asyncio.ensure_future(AgentMessenger.request_network_status(row["socket_path"], timeout=3)) for row in rows
    ]
    try:
        for row, ask in zip(rows, asks):
            status = await ask
            # An older agent sends no network name; its rows still say it is on one.
            if status and (status.get("network") or status.get("agents")):
                yield row, status
    finally:
        for ask in asks:
            ask.cancel()
