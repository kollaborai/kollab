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
from kollabor_plugins.packages import files_sha256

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


def confirmed_run_exit(row: dict) -> bool:
    return row.get("run_id") not in _starting and plugin_runs.confirmed_process_exit(row)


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
    if row and row.get("awaiting_resume") and (
        time.time() >= row.get("resume_deadline", 0) or not row.get("pid")
        or not _pid_matches_start_time(row["pid"], row.get("started_at"))
    ):
        plugin_runs.release_retained(path, run_id)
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
            **({"solo": True} if spec.get("allow_resume") else {}),
            **{key: spec[key] for key in ("model", "effort") if spec.get(key)},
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
        if spec.get("allow_resume"):
            plugin_runs.finish_launch(path, run_id)
        _starting.pop(run_id, None)


def _check_retained_start_approval(context, revision):
    """Recheck the package while holding the lifecycle/admission lock."""
    from kollabor_plugins.packages import _read_registry
    from kollabor_plugins.services import _approved_service_root

    home = Path.home() / ".kollab"
    try:
        registry = _read_registry(home / "plugins.json")
        root, record = _approved_service_root(home, registry, context.id)
        if root.resolve() != context.root.resolve() or "agents" not in record.get("granted", []):
            raise ValueError("Grant or root changed")
        if not context.id.endswith("@dev") and (record.get("enabled") is not True or context.id in registry["dev"]):
            raise ValueError("Plugin disabled or shadowed")
        if files_sha256(root) != revision:
            raise ValueError("Plugin revision changed")
    except (OSError, TypeError, ValueError) as exc:
        raise Refused("Plugin approval changed before run admission", 409) from exc


async def start_run(context, body: dict, *, used_today: int) -> dict:
    spec = check_request(context.id, context.secrets.grants, body)
    spec["folder"] = folder_or_400(spec["folder"])
    retention = {}
    if spec["allow_resume"]:
        if "agents" not in (context.manifest or {}).get("uses", []):
            raise Refused("Resumable run requires a declared agents capability")
        retention = {
            "allow_resume": True,
            "revision": files_sha256(context.root),
            "folder": spec["folder"],
            "approval": spec["approval"],
            "tools": spec["tools"],
            "launch_pending": True,
        }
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
    if spec["allow_resume"]:
        # Preserve trusted host isolation, never copy a plugin-supplied variable.
        for name in ("KOLLAB_HUB_SOCKET_ROOT", "KOLLAB_RUNTIME_ORIGINAL_HOME", "KOLLAB_RUNTIME_CHANNEL"):
            if os.environ.get(name):
                env[name] = os.environ[name]
        # Source engine children must run this candidate, not a different
        # site's installed kollab. Derive the source path from our own module,
        # not the ambient PYTHONPATH or plugin-controlled working directory.
        checkout = Path(__file__).resolve().parents[4]
        if (checkout / "kollabor_cli_main.py").is_file() and (checkout / "packages").is_dir():
            sources = sorted(p / "src" for p in (checkout / "packages").iterdir() if (p / "src").is_dir())
            env["PYTHONPATH"] = os.pathsep.join(str(p) for p in [checkout, *sources])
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
    for row in plugin_runs.all_rows(path):
        if row["status"] == "running" or row.get("awaiting_resume"):
            _settle(path, row["run_id"])
    try:
        _lingering(path)  # signal overdue transitional daemons
        limit = settings.get("max_concurrent_runs", DEFAULT_MAX_CONCURRENT)
        plugin_runs.add_row(path, {
            "run_id": run_id, "session_id": session_id, "status": "running", "spawning": True,
            "plugin": (context.manifest or {}).get("name") or context.id,
            "created_at": time.time(), "deadline": time.time() + spec["timeout_s"],
            "max_tokens": spec["max_tokens"], "input": 0, "output": 0, "pid": 0,
            "started_at": None, "labels": spec["labels"], "brief": spec["brief"], **retention,
        }, max_running=limit, occupies_slot=_occupies_slot,
           before_add=(lambda: _check_retained_start_approval(context, retention["revision"])) if retention else None)
    except plugin_runs.RunEnded as exc:
        raise Refused(str(exc), 429) from exc
    _starting[run_id] = asyncio.create_task(_launch(path, run_id, session_id, spec, env))
    return {"run_id": run_id, "session_id": session_id}


def _occupies_slot(row: dict) -> bool:
    """Count each live/pending retained daemon once, inside the run-table lock."""
    if row.get("successor_run_id"):
        return False  # the current successor owns this same daemon's slot
    if row["status"] == "running" or row.get("awaiting_resume"):
        return True
    if row.get("allow_resume"):
        return not confirmed_run_exit(row)
    if row["status"] == "done":
        return False
    return bool(plugin_runs.spawning(row) or (
        row.get("pid") and _pid_matches_start_time(row["pid"], row.get("started_at"))
    ))


def _lingering(path: Path) -> int:
    """Count/signal the transitional daemons not currently running or waiting."""
    count = 0
    for row in plugin_runs.all_rows(path):
        if row["status"] == "running" or row.get("awaiting_resume") or not _occupies_slot(row):
            continue
        count += 1
        if row.get("pid") and time.time() > row.get("finished_at", 0) + 90:
            _stop_process(row)
    return count


def _running(path: Path) -> list[str]:
    return [row["run_id"] for row in plugin_runs.running_rows(path)]


def plugin_agents_by_pid(home: Path) -> dict[int, dict[str, str]]:
    """Daemon pid -> what a chat list row says about its plugin, for every running plugin agent.

    ``plugin`` is the name the sidebar groups on. ``plugin_session`` is the id the plugin got when it
    started the run: the agent itself is listed under its own id (``k.agents.open`` needs both).
    """
    agents: dict[int, dict[str, str]] = {}
    for path in (home / "plugin-data").glob("*/run/runs.json"):
        try:
            for row in plugin_runs.all_rows(path):
                if row["status"] != "running" and not row.get("awaiting_resume"):
                    continue
                pid = row.get("pid")
                if pid and row.get("plugin") and _pid_matches_start_time(pid, row.get("started_at")):
                    agents[pid] = {"plugin": row["plugin"], "plugin_session": row.get("session_id", "")}
        except (OSError, ValueError, KeyError, TypeError):
            logger.warning("cannot read plugin run table %s", path.parent.parent.name)
    return agents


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
    retained_details = {}
    if row.get("allow_resume"):
        stopped = confirmed_run_exit(row)
        retained_details = {"resumable": bool(row.get("awaiting_resume")), "session_closed": stopped}
        if row["status"] == "cancelled":
            retained_details["cancellation_confirmed"] = stopped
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
        **retained_details,
    }


async def resume_run(context, *, previous_run_id: str, answer_text: str, idempotency_key: str, used_today: int) -> dict:
    if "agents" not in context.secrets.grants or "agents" not in (context.manifest or {}).get("uses", []):
        raise Refused("Resumable run requires declared and approved agents")
    for value, limit in ((previous_run_id, 128), (answer_text, 16000), (idempotency_key, 200)):
        if not isinstance(value, str) or not value.strip() or len(value) > limit:
            raise Refused("Invalid answer request", 400)
    path = _table(context)
    row = _settle(path, previous_run_id)
    if row is None:
        raise Refused("Previous run not found", 404)
    revision = files_sha256(context.root)
    alive = bool(row.get("pid") and _pid_matches_start_time(row["pid"], row.get("started_at")))
    # Replay is checked inside the atomic transaction, before any admission checks.
    # No new turn if budget, folder, process, approval or revision have changed.
    cap = context.settings.get().get("max_tokens_per_day", 2_000_000)
    admissible = alive and used_today < cap and row.get("approval") == "ask" and row.get("tools") is not None
    if admissible:
        try:
            admissible = folder_or_400(row["folder"]) == row["folder"]
        except Exception:
            admissible = False
    try:
        return plugin_runs.resume_row(path, previous_run_id, uuid.uuid4().hex,
                                      idempotency_key, answer_text, revision, admit=admissible)
    except plugin_runs.RunEnded as exc:
        raise Refused(str(exc), 409) from exc


def close_run(context, run_id: str) -> dict:
    path = _table(context)
    row = plugin_runs.read_row(path, run_id)
    if row is None:
        raise Refused("Run not found", 404)
    if row["status"] == "running" or row.get("successor_run_id"):
        raise Refused("Close requires the current completed turn", 409)
    try:
        plugin_runs.release_retained(path, run_id, strict=True)
    except plugin_runs.RunEnded as exc:
        raise Refused(str(exc), 409) from exc
    return get_run(context, run_id)


def cancel_run(context, run_id: str) -> dict:
    path = _table(context)
    row = plugin_runs.read_row(path, run_id)
    if row is None:
        raise Refused("Run not found", 404)
    try:
        cancelled = plugin_runs.cancel_current(path, run_id)
    except plugin_runs.RunEnded as exc:
        raise Refused(str(exc), 409) from exc
    if cancelled["status"] == "cancelled":
        _stop_process(cancelled)
    return get_run(context, run_id)
