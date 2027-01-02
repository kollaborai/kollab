"""A daemon started for one plugin agent run: send the brief, record, exit."""

import asyncio
import json
import logging
import os
import queue
import signal
import time

import psutil

from kollabor_config.plugin_runs import (
    RUN_ID_ENV,
    RunEnded,
    RunGuard,
    claim_successor,
    guard_from_env,
    release_retained,
    set_process,
)

logger = logging.getLogger(__name__)
_REQUEST_ID = "plugin-run"


def _messages(llm):
    for message in getattr(llm, "conversation_history", []) or []:
        get = message.get if isinstance(message, dict) else lambda key, m=message: getattr(m, key, None)
        yield get("role"), str(get("content") or "")


def _final_text(llm) -> str:
    return next((text for role, text in reversed(list(_messages(llm))) if role == "assistant"), "")


def _transcript(llm, limit: int = 100_000) -> str:
    return "\n\n".join(f"{role}: {text}" for role, text in _messages(llm) if role != "system")[-limit:]


async def _one_turn(app, brief: str, seconds: float, request_id: str = _REQUEST_ID) -> dict:
    from kollabor.llm.client_turns import ClientTurnBroker

    bus = app.event_bus
    acp = bus.get_service("acp_orchestrator")
    if acp is not None and acp.active:
        raise RuntimeError("ACP Profiles cannot be used for plugin runs: their token limit cannot be enforced")
    tap = bus.get_service("display_tap")
    if tap is None:
        raise RuntimeError("daemon event stream is unavailable")
    broker = bus.get_service("client_turn_broker")
    if broker is None:
        broker = ClientTurnBroker(app.llm_service, bus)
        bus.register_service("client_turn_broker", broker)
    events = tap.subscribe(request_id)
    try:
        accepted = broker.submit(brief, request_id)
        if not accepted.get("accepted"):
            raise RuntimeError(accepted.get("reason", "the brief was refused"))
        async with asyncio.timeout(seconds):
            while True:
                try:
                    event = events.get_nowait()
                except queue.Empty:
                    await asyncio.sleep(0.05)
                    continue
                if event.get("type") == "turn_complete" and event.get("request_id") == request_id:
                    return event
    finally:
        tap.unsubscribe(request_id)


def _runtime_binding(app):
    llm = app.llm_service
    api = getattr(llm, "api_service", None)
    profile = getattr(llm, "profile_manager", None)
    conversation = getattr(llm, "conversation_logger", None)
    return (id(llm), id(api), getattr(api, "effective_provider_type", None),
            getattr(api, "effective_model", None), getattr(profile, "active_profile_name", None),
            getattr(profile, "active_loadout_name", None), getattr(conversation, "session_id", None),
            list(_messages(llm)))


async def _wait_for_answer(guard, pid, started_at):
    while True:
        row = guard.row()
        if not row:
            return None
        if row.get("successor_run_id"):
            return claim_successor(guard.path, guard.run_id, pid=pid, started_at=started_at)
        if not row.get("awaiting_resume"):
            return None
        if time.time() >= row["resume_deadline"]:
            # Atomically release, then check for a successor admitted just before expiry.
            release_retained(guard.path, guard.run_id)
            return claim_successor(guard.path, guard.run_id, pid=pid, started_at=started_at)
        await asyncio.sleep(0.1)


async def drive(app) -> None:
    guard = guard_from_env()
    if guard is None:
        return
    try:
        pid, started_at = os.getpid(), psutil.Process().create_time()
        set_process(guard.path, guard.run_id, pid, started_at)
        expected_binding = None
        while True:
            left = guard.check()
            row = guard.row()
            brief = row["brief"]
            retained = bool(row.get("allow_resume"))
            if retained and expected_binding is not None and _runtime_binding(app) != expected_binding:
                raise RuntimeError("Retained agent conversation or profile changed")
            mode = (
                "TRUST_ALL"
                if not retained
                and os.environ.get("KOLLAB_PLUGIN_RUN_APPROVAL") == "trust_all"
                else "CONFIRM_ALL"
            )
            if mode == "CONFIRM_ALL":
                app.event_bus.get_service("permission_manager").use_saved_approvals = False
            await app._local_state_service.set_approval_mode(mode, persist=False)
            tools = json.dumps(row["tools"]) if retained else os.environ.get("KOLLAB_PLUGIN_RUN_TOOLS")
            if tools is not None:
                scope = json.loads(tools)
                app.llm_service.tool_executor.set_run_tool_scope(scope)
                if retained:
                    # Scope native and MCP calls; the daemon must not reopen tools
                    # when it resumes after its previous turn.
                    app.llm_service.mcp_integration.set_run_tool_scope(scope)
                    await app.llm_service.tool_executor._notify_scope_change()
            prior = list(_messages(app.llm_service)) if retained else []
            # Each continuation uses its own exact broker request ID. The process,
            # app, conversation and narrowed tools remain the same.
            if retained:
                end = await _one_turn(app, brief, left, request_id=guard.run_id)
            else:
                end = await _one_turn(app, brief, left)
            failed = (
                end.get("stop_reason") != "end_turn"
                if retained
                else end.get("stop_reason") in {"error", "cancelled"}
            )
            row = guard.row()
            over = row["input"] + row["output"] > row["max_tokens"]
            status = "failed" if failed else "capped" if over else "done"
            final = _final_text(app.llm_service)
            if retained:
                after = list(_messages(app.llm_service))
                # A retained run must not return the previous question as its
                # answer if no new assistant output was appended. If compaction
                # replaced the history prefix, fail closed instead of guessing.
                final = (
                    next(
                        (
                            text
                            for role, text in reversed(after[len(prior) :])
                            if role == "assistant"
                        ),
                        "",
                    )
                    if after[: len(prior)] == prior
                    else ""
                )
                if not final and status == "done":
                    status = "failed"
            guard.finish(status, wait_for_resume=retained,
                         final_text=final,
                         transcript=_transcript(app.llm_service), error=str(end.get("error") or ""))
            if not retained or status != "done":
                return
            expected_binding = _runtime_binding(app)
            next_id = await _wait_for_answer(guard, pid, started_at)
            if next_id is None:
                return
            os.environ[RUN_ID_ENV] = next_id
            guard = RunGuard(guard.path, next_id)
    except TimeoutError:
        guard.finish("timeout", final_text=_final_text(app.llm_service))
    except RunEnded:
        pass
    except Exception as exc:
        logger.exception("plugin agent run failed")
        guard.finish("failed", error=type(exc).__name__ + ": " + str(exc)[:200])
    finally:
        signal.raise_signal(signal.SIGTERM)
