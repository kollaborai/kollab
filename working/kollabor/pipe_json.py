"""Machine-readable results for a single pipe-mode run."""

import contextlib
import io
import json
import time

from kollabor_ai.usage_ledger import build_turn_record, resolve_pricing
from kollabor_events import EventType, Hook, HookPriority

MAX_TURNS_EXIT_CODE = 125


class PipeResult:
    def __init__(self, price_table=None):
        self.price_table = price_table if isinstance(price_table, dict) else {}
        self.result = ""
        self.streaming_result = ""
        self.response_complete = False
        self.error = None
        self.tool_calls = []
        self.rows = []
        self.acp_tools = {}
        self.acp_stop = None
        self.acp_error = None

    def semantic(self, event):
        if event.get("type") == "token" and isinstance(event.get("text"), str):
            if self.response_complete:
                self.streaming_result = ""
                self.response_complete = False
            self.streaming_result += event["text"]
        elif event.get("type") == "tool_result" and event.get("acp_passthrough"):
            self.acp_tools[event.get("tool_id")] = {
                "name": event.get("tool_name"), "success": event.get("success"),
            }
        elif event.get("type") == "error" and event.get("request_id"):
            self.acp_error = event.get("message") or event.get("error")
        elif event.get("type") == "turn_complete" and event.get("request_id"):
            self.acp_stop = event.get("stop_reason")
            if self.acp_stop == "error":
                self.acp_error = event.get("error") or self.acp_error or "Harness failed"

    async def response(self, data, event):
        text = data.get("clean_response", data.get("response_text"))
        if isinstance(text, str):
            self.result = text
            self.response_complete = True
        return data

    async def tool(self, data, event):
        tool = data.get("tool_data") or {}
        result = data.get("result") or {}
        self.tool_calls.append({
            "name": tool.get("name") or result.get("tool_type") or tool.get("type"),
            "success": result.get("success"),
        })
        return data

    async def usage(self, data, event):
        input_tokens = data.get("reported_input_tokens", data.get("input_tokens"))
        output_tokens = data.get("reported_output_tokens", data.get("output_tokens"))
        row = build_turn_record(
            ts=time.time(), agent="", lane="", pr="",
            provider=str(data.get("provider") or ""),
            model=str(data.get("model") or "unknown"),
            usage_source=str(data.get("usage_source") or "none"),
            input_tokens=input_tokens, output_tokens=output_tokens,
            cache_read_tokens=data.get("cache_read_tokens"),
            cache_write_tokens=data.get("cache_creation_tokens"), wall_ms=None,
            price_table=self.price_table,
        )
        for field, key, value in (("input_tokens", "tokens_in", input_tokens),
                                  ("output_tokens", "tokens_out", output_tokens)):
            if value is None or data.get(f"{field}_known") is False:
                row[key] = None
        if (data.get("usage_source") != "none" and output_tokens is not None
                and data.get("output_tokens_known") is not False):
            row["tokens_out"] = output_tokens
        if row["tokens_in"] is None or row["tokens_out"] is None:
            row["cost_usd"] = None
        self.rows.append(row)
        return data

    async def failure(self, data, event):
        self.error = str(data.get("message") or data.get("error") or "Request failed")
        return data

    def totals(self):
        def total(key):
            values = [row.get(key) for row in self.rows]
            return sum(values) if values and all(value is not None for value in values) else None

        cost = total("cost_usd")
        return {
            "input_tokens": total("tokens_in"),
            "output_tokens": total("tokens_out"),
            "cost_usd": round(cost, 8) if cost is not None else None,
        }


class PipeBudget:
    """Evaluate per-invocation limits from usage-ledger turn rows."""

    def __init__(self, max_tokens=None, max_cost=None, price_table=None):
        self.max_tokens = max_tokens
        self.max_cost = max_cost
        self.price_table = price_table if isinstance(price_table, dict) else {}
        self.rows = []
        self.stop_reason = None
        self.error = None

    @property
    def token_total(self):
        totals = [
            (row.get("tokens_in"), row.get("tokens_out")) for row in self.rows
        ]
        if not totals or any(a is None or b is None for a, b in totals):
            return None
        return sum(a + b for a, b in totals)

    @property
    def cost_total(self):
        costs = [row.get("cost_usd") for row in self.rows]
        if not costs or any(cost is None for cost in costs):
            return None
        return sum(costs)

    @property
    def request_count(self):
        return len(self.rows)

    def preflight(self, provider, model):
        if self.max_cost is None:
            return None
        if resolve_pricing(provider, model, self.price_table) is None:
            self.stop_reason = "budget"
            self.error = (
                f"Cannot enforce --max-cost: no known price for "
                f"{provider or 'unknown provider'}/{model or 'unknown model'}"
            )
            return self.error
        return None

    def record_usage(self, data):
        row = build_turn_record(
            ts=time.time(), agent="", lane="", pr="",
            provider=str(data.get("provider") or ""),
            model=str(data.get("model") or "unknown"),
            usage_source=str(data.get("usage_source") or "none"),
            input_tokens=data.get("input_tokens"),
            output_tokens=data.get("output_tokens"),
            cache_read_tokens=data.get("cache_read_tokens"),
            cache_write_tokens=data.get("cache_creation_tokens"),
            wall_ms=None, price_table=self.price_table,
        )
        for field, key in (("input_tokens_known", "tokens_in"),
                            ("output_tokens_known", "tokens_out")):
            if data.get(field) is False:
                row[key] = None
        if row["tokens_in"] is None or row["tokens_out"] is None:
            row["cost_usd"] = None
        self.rows.append(row)

    async def usage_hook(self, data, event):
        self.record_usage(data)
        return data

    def response(self, data):
        reached = (
            self.max_tokens is not None
            and self.token_total is not None
            and self.token_total >= self.max_tokens
        ) or (
            self.max_cost is not None
            and self.cost_total is not None
            and self.cost_total >= self.max_cost
        )
        if reached:
            self.stop_reason = "budget"
            data["turn_complete"] = True
            data["_pipe_budget_stop"] = True
        return data

    async def response_hook(self, data, event):
        return self.response(data)


async def run_json_pipe(app, text, timeout, max_turns=None):
    config = getattr(app, "config", None)
    price_table = config.get("plugins.usage_ledger.price_table", {}) if config is not None else {}
    recorder = PipeResult(price_table)
    for event_type, callback in (
        (EventType.LLM_RESPONSE_POST, recorder.response),
        (EventType.TOOL_CALL_POST, recorder.tool),
        (EventType.LLM_REQUEST_POST, recorder.usage),
        (EventType.LLM_REQUEST_ERROR, recorder.failure),
    ):
        await app.event_bus.register_hook(Hook(
            name=f"pipe_json_{event_type.value}", plugin_name="pipe_json",
            event_type=event_type, priority=HookPriority.DISPLAY.value, callback=callback,
        ))
    tap = None
    if callable(getattr(app.event_bus, "get_service", None)):
        from kollabor_tui.display_tap import DisplayTap

        tap = app.event_bus.get_service("display_tap")
        if tap is None:
            tap = DisplayTap()
            app.event_bus.register_service("display_tap", tap)
        tap.add_listener(recorder.semantic)
    coordinator = getattr(getattr(app, "renderer", None), "message_coordinator", None)
    previous_tap = getattr(coordinator, "_display_tap", None) if coordinator else None
    if coordinator is not None and tap is not None:
        coordinator._display_tap = tap
    code = 0
    with contextlib.redirect_stdout(io.StringIO()):
        try:
            if max_turns is None:
                await app.start_pipe_mode(text, timeout=timeout)
            else:
                await app.start_pipe_mode(
                    text, timeout=timeout, max_turns=max_turns
                )
        except SystemExit as exc:
            code = exc.code if isinstance(exc.code, int) else 1
        except Exception as exc:
            recorder.error = str(exc) or type(exc).__name__
            code = 1
    if coordinator is not None and tap is not None:
        coordinator._display_tap = previous_tap
    if tap is not None:
        tap.remove_listener(recorder.semantic)
    service = getattr(app, "llm_service", None)
    manager = getattr(service, "conversation_manager", None)
    messages = getattr(manager, "messages", [])
    if isinstance(messages, list):
        for message in reversed(messages):
            if not isinstance(message, dict) or message.get("role") == "user":
                break
            metadata = message.get("metadata") or {}
            if message.get("role") == "assistant" and metadata.get("provider") == "acp":
                recorder.result = message.get("content") or ""
                if not recorder.acp_tools:
                    for tool in metadata.get("tool_calls") or []:
                        recorder.acp_tools[tool.get("id")] = {
                            "name": tool.get("name"),
                            "success": (True if tool.get("status") == "completed" else
                                        False if tool.get("status") == "failed" else None),
                        }
                recorder.acp_stop = recorder.acp_stop or metadata.get("stop_reason")
                break
    if code == 124 and not recorder.response_complete and recorder.streaming_result:
        recorder.result = recorder.streaming_result
    recorder.tool_calls.extend(recorder.acp_tools.values())
    recorder.result = getattr(app, "_pipe_json_result", recorder.result)
    recorder.error = getattr(app, "_pipe_json_error", None) or recorder.error
    if recorder.acp_stop and recorder.acp_stop != "end_turn" and code != 124:
        recorder.error = recorder.acp_error or f"Harness stopped: {recorder.acp_stop}"
    if code == MAX_TURNS_EXIT_CODE:
        status = "max_turns"
        recorder.error = recorder.error or "Stopped at the turn limit"
    elif code == 124:
        status = "timeout"
        recorder.error = f"Timeout reached after {timeout}s"
    elif getattr(app, "_pipe_budget_status", None) == "budget":
        status = "budget"
        code = 3
        recorder.error = getattr(app, "_pipe_budget_error", None)
    elif code or recorder.error:
        status = "error"
        recorder.error = recorder.error or f"Pipe run exited with status {code}"
        code = 1
    else:
        status = "finished"
    result = {
        "result": recorder.result, "status": status, "error": recorder.error,
        "tool_calls": recorder.tool_calls, "usage": recorder.totals(),
        "session": getattr(manager, "current_session_id", None),
    }
    print(json.dumps(result))
    return code
