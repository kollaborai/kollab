"""Start, read and cancel a plugin's agent runs.

Each run is a detached daemon that enforces its own limits and records its own
end (kollabor.plugin_run), so nothing here has to stay alive for a run to end.
"""

import asyncio
import logging
import os
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

import psutil

from kollabor_config import plugin_runs
from kollabor_plugins.agent_runs import Refused, check_request, run_environment

from .daemon_pool import _pid_matches_start_time, get_daemon_pool
from .workspace_folder import folder_or_400

logger = logging.getLogger(__name__)
DEFAULT_MAX_CONCURRENT = 4
_STARTING_GRACE_S = 120
_END_GRACE_S = 30
_starting: dict[str, asyncio.Task] = {}


def _table(context) -> Path:
    path = context.data / "run" / "runs.json"
    if path.is_symlink() or path.parent.is_symlink():
        raise Refused("Plugin run folder cannot be a symlink", 409)
    return path


def _kill(process) -> None:
    try:
        process.kill()
    except psutil.Error:
        pass  # already gone


def _stop_process(row: dict) -> None:
    pid, started = row.get("pid"), row.get("started_at")
    if not pid:
        return
    try:
        process = psutil.Process(pid)  # opened before the check: psutil refuses a pid reused after this
        if _pid_matches_start_time(pid, started):
            process.terminate()
            # A daemon takes up to a minute to stop by itself; one that ignores SIGTERM is killed.
            # ponytail: in-process timer, lost if the engine exits first
            timer = threading.Timer(90, lambda: _kill(process))
            timer.daemon = True
            timer.start()
    except psutil.Error as exc:
            logger.warning("could not stop plugin run daemon %s: %s", pid, type(exc).__name__)


def _settle(path: Path, run_id: str) -> dict | None:
    """The row, after marking a run whose daemon is gone or overdue."""
    row = plugin_runs.read_row(path, run_id)
    if row is None or row["status"] != "running":
        _lingering(path)  # a stopped daemon that outlived an engine restart is signalled again here
        return row
    pid = row.get("pid")
    if time.time() > row["deadline"] + _END_GRACE_S:
        plugin_runs.finish_row(path, run_id, "timeout")
        _stop_process(row)
    elif pid and not _pid_matches_start_time(pid, row.get("started_at")):
        plugin_runs.finish_row(path, run_id, "failed", error="the agent exited without a result")
    elif not pid and run_id not in _starting and time.time() > row["created_at"] + _STARTING_GRACE_S:
        plugin_runs.finish_row(path, run_id, "failed", error="the agent never started")
    return plugin_runs.read_row(path, run_id)


async def _launch(path: Path, run_id: str, session_id: str, spec: dict, env: dict) -> None:
    pool = get_daemon_pool()
    try:
        handle = await pool.spawn(
            session_id, profile=spec["loadout"], agent=spec["agent"],
            workspace=spec["folder"], base_env=env,
        )
        plugin_runs.set_process(path, run_id, handle.pid, handle.process_started_at)
        # Detached: an engine shutdown or crash must leave the run going.
        await pool.detach(session_id)
        row = plugin_runs.read_row(path, run_id)
        if row and row["status"] == "cancelled":
            _stop_process({"pid": handle.pid, "started_at": handle.process_started_at})
    except Exception as exc:
        plugin_runs.set_process(path, run_id, 0, None)  # nothing will appear: the row is final
        logger.warning("plugin run %s failed to start: %s", run_id, type(exc).__name__)
        plugin_runs.finish_row(path, run_id, "failed", error=f"the agent did not start ({type(exc).__name__})")
    finally:
        _starting.pop(run_id, None)


async def start_run(context, body: dict, *, used_today: int) -> dict:
    spec = check_request(context.id, context.secrets.grants, body)
    spec["folder"] = folder_or_400(spec["folder"])
    settings = context.settings.get()
    cap = settings.get("max_tokens_per_day", 2_000_000)
    if used_today >= cap:
        raise Refused(f"{context.id} reached its daily token limit", 429)
    secrets = {}
    for name in spec["secrets"]:
        secrets[name] = context.secrets.get(name)
        if not secrets[name]:
            raise Refused(f"Secret {name} is not set", 409)
    path = _table(context)
    tool_home = path.parent / "home"
    tool_home.mkdir(parents=True, exist_ok=True, mode=0o700)
    run_id, session_id = uuid.uuid4().hex, f"plugin-{uuid.uuid4().hex[:16]}"
    env = run_environment(dict(os.environ), tool_home=tool_home, extra=spec["env"], secrets=secrets)
    env.update({
        plugin_runs.RUN_FILE_ENV: str(path),
        plugin_runs.RUN_ID_ENV: run_id,
        "KOLLAB_PLUGIN_RUN_APPROVAL": spec["approval"],
        "KOLLAB_USAGE_LANE": f"plugin:{context.id}",
        "KOLLAB_USAGE_PR": spec["labels"].get("pr", ""),
    })
    if spec["tools"] is not None:
        import json

        env["KOLLAB_PLUGIN_RUN_TOOLS"] = json.dumps(spec["tools"])
    for row in _running(path):
        _settle(path, row)
    try:
        limit = settings.get("max_concurrent_runs", DEFAULT_MAX_CONCURRENT) - _lingering(path)
        plugin_runs.add_row(path, {
            "run_id": run_id, "session_id": session_id, "status": "running", "spawning": True,
            "plugin": (context.manifest or {}).get("name") or context.id,
            "created_at": time.time(), "deadline": time.time() + spec["timeout_s"],
            "max_tokens": spec["max_tokens"], "input": 0, "output": 0, "pid": 0,
            "started_at": None, "labels": spec["labels"], "brief": spec["brief"],
        }, max_running=limit)
    except plugin_runs.RunEnded as exc:
        raise Refused(str(exc), 429) from exc
    _starting[run_id] = asyncio.create_task(_launch(path, run_id, session_id, spec, env))
    return {"run_id": run_id, "session_id": session_id}


def _lingering(path: Path) -> int:
    """Stopped runs whose daemon is still alive: they keep their slot, and are signalled again after the grace."""
    count = 0
    for row in plugin_runs.all_rows(path):
        pid = row.get("pid")
        if row["status"] in {"running", "done"}:
            continue
        if plugin_runs.spawning(row):
            count += 1
            continue
        if not pid or not _pid_matches_start_time(pid, row.get("started_at")):
            continue
        count += 1
        if time.time() > row.get("finished_at", 0) + 90:
            _stop_process(row)
    return count


def _running(path: Path) -> list[str]:
    return [row["run_id"] for row in plugin_runs.running_rows(path)]


def plugin_names_by_pid(home: Path) -> dict[int, str]:
    """Daemon pid -> plugin name for every running plugin agent (the sidebar groups on it)."""
    names: dict[int, str] = {}
    for path in (home / "plugin-data").glob("*/run/runs.json"):
        try:
            for row in plugin_runs.running_rows(path):
                pid = row.get("pid")
                if pid and row.get("plugin") and _pid_matches_start_time(pid, row.get("started_at")):
                    names[pid] = row["plugin"]
        except (OSError, ValueError, KeyError, TypeError):
            logger.warning("cannot read plugin run table %s", path.parent.parent.name)
    return names


def _cost(row: dict) -> float | None:
    """USD from the price list the usage ledger uses; unknown price or no usage is None, never 0."""
    if not row.get("model") or not (row["input"] or row["output"] or row.get("cached")):
        return None
    from kollabor_ai.usage_ledger import price_usage, resolve_pricing

    pricing = resolve_pricing(row.get("provider", ""), row["model"])
    cached = row.get("cached", 0)
    return price_usage(pricing, row["input"] + cached, row["output"], cached)


def get_run(context, run_id: str) -> dict:
    row = _settle(_table(context), run_id)
    if row is None:
        raise Refused("Run not found", 404)
    result = row.get("result") or {}
    return {
        "status": row["status"],
        "final_text": result.get("final_text", ""),
        "transcript": result.get("transcript", ""),
        "error": result.get("error", ""),
        "usage": {
            "input": row["input"], "cached": row.get("cached", 0), "output": row["output"],
            "cost": _cost(row), "model": row.get("model"),
        },
        "session_id": row["session_id"],
        "started": datetime.fromtimestamp(row["created_at"]).astimezone().isoformat(),
    }


def cancel_run(context, run_id: str) -> dict:
    path = _table(context)
    row = plugin_runs.read_row(path, run_id)
    if row is None:
        raise Refused("Run not found", 404)
    plugin_runs.finish_row(path, run_id, "cancelled")
    _stop_process(row)
    return get_run(context, run_id)
