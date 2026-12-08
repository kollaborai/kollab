"""A daemon started for one plugin agent run: send the brief, record, exit."""

import asyncio
import json
import logging
import os
import queue
import signal

import psutil

from kollabor_config.plugin_runs import RunEnded, guard_from_env, set_process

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


async def _one_turn(app, brief: str, seconds: float) -> dict:
    from kollabor.llm.client_turns import ClientTurnBroker

    bus = app.event_bus
    acp = bus.get_service("acp_orchestrator")
    if acp is not None and acp.active:
        raise RuntimeError("ACP loadouts cannot be used for plugin runs: their token limit cannot be enforced")
    tap = bus.get_service("display_tap")
    if tap is None:
        raise RuntimeError("daemon event stream is unavailable")
    broker = bus.get_service("client_turn_broker")
    if broker is None:
        broker = ClientTurnBroker(app.llm_service, bus)
        bus.register_service("client_turn_broker", broker)
    events = tap.subscribe(_REQUEST_ID)
    try:
        accepted = broker.submit(brief, _REQUEST_ID)
        if not accepted.get("accepted"):
            raise RuntimeError(accepted.get("reason", "the brief was refused"))
        async with asyncio.timeout(seconds):
            while True:
                try:
                    event = events.get_nowait()
                except queue.Empty:
                    await asyncio.sleep(0.05)
                    continue
                if event.get("type") == "turn_complete" and event.get("request_id") == _REQUEST_ID:
                    return event
    finally:
        tap.unsubscribe(_REQUEST_ID)


async def drive(app) -> None:
    guard = guard_from_env()
    if guard is None:
        return
    try:
        # The daemon records itself too, so a run stays stoppable if the engine exits while spawning it.
        set_process(guard.path, guard.run_id, os.getpid(), psutil.Process().create_time())
        left = guard.check()
        brief = guard.row()["brief"]
        mode = "TRUST_ALL" if os.environ.get("KOLLAB_PLUGIN_RUN_APPROVAL") == "trust_all" else "CONFIRM_ALL"
        if mode == "CONFIRM_ALL":  # "ask" means ask: approvals saved in this project do not count
            app.event_bus.get_service("permission_manager").use_saved_approvals = False
        await app._local_state_service.set_approval_mode(mode, persist=False)
        tools = os.environ.get("KOLLAB_PLUGIN_RUN_TOOLS")
        if tools is not None:
            app.llm_service.tool_executor.set_run_tool_scope(json.loads(tools))
        end = await _one_turn(app, brief, left)
        failed = end.get("stop_reason") in {"error", "cancelled"}
        row = guard.row()
        over = row["input"] + row["output"] > row["max_tokens"]
        guard.finish(
            "failed" if failed else "capped" if over else "done",
            final_text=_final_text(app.llm_service),
            transcript=_transcript(app.llm_service),
            error=str(end.get("error") or ""),
        )
    except TimeoutError:
        guard.finish("timeout", final_text=_final_text(app.llm_service))
    except RunEnded:
        pass
    except Exception as exc:
        logger.exception("plugin agent run failed")
        guard.finish("failed", error=type(exc).__name__ + ": " + str(exc)[:200])
    finally:
        # The daemon's ordinary stop. `app.running = False` alone leaves a
        # detached daemon waiting on its input task.
        signal.raise_signal(signal.SIGTERM)
