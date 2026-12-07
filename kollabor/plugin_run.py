"""A daemon started for one plugin agent run: send the brief, record, exit."""

import asyncio
import json
import logging
import os
import queue

from kollabor_config.plugin_runs import RunEnded, guard_from_env

logger = logging.getLogger(__name__)
_REQUEST_ID = "plugin-run"


def _final_text(llm) -> str:
    for message in reversed(getattr(llm, "conversation_history", []) or []):
        role = getattr(message, "role", None) or (isinstance(message, dict) and message.get("role"))
        if role == "assistant":
            return str(getattr(message, "content", None) or (isinstance(message, dict) and message.get("content")) or "")
    return ""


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
        left = guard.check()
        brief = guard.row()["brief"]
        mode = "TRUST_ALL" if os.environ.get("KOLLAB_PLUGIN_RUN_APPROVAL") == "trust_all" else "DEFAULT"
        await app._local_state_service.set_approval_mode(mode, persist=False)
        tools = os.environ.get("KOLLAB_PLUGIN_RUN_TOOLS")
        if tools is not None:
            app.llm_service.tool_executor.set_bundle_scope(json.loads(tools))
        end = await _one_turn(app, brief, left)
        failed = end.get("stop_reason") in {"error", "cancelled"}
        guard.finish(
            "failed" if failed else "done",
            final_text=_final_text(app.llm_service),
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
        app.running = False
