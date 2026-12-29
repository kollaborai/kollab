"""ACP protocol v2 behind the calls ACPRunner already makes.

The runner and orchestrator speak the v1 shapes. This module owns the strict v2
connection and translates both directions, so the two versions share one turn
pipeline until v1 is removed (#3433).
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import acp
from acp.experimental import v2 as acp_v2
from acp.schema import AllowedOutcome

_OPTION_KINDS = {"allow_once", "allow_always", "reject_once", "reject_always"}
_PASSED_UPDATES = {"available_commands_update", "usage_update", "session_info_update"}
DEFAULT_STATE_TIMEOUT = 60.0


def _dump(model: Any) -> dict[str, Any]:
    return model.model_dump(mode="json", by_alias=True, exclude_unset=True)


class _Wire:
    """A translated frame, readable the way the runner reads SDK models."""

    def __init__(self, payload: dict[str, Any]):
        self._payload = payload
        if "toolCallId" in payload:
            self.toolCallId = payload["toolCallId"]

    def model_dump(self, **_kwargs: Any) -> dict[str, Any]:
        return dict(self._payload)


def config_rows(options: Any) -> list[dict[str, Any]]:
    """Map v2 config options to the v1 keys the model panel and runner use."""
    rows = []
    for option in options or []:
        row = option if isinstance(option, dict) else option.model_dump(
            mode="json", by_alias=True, exclude_none=True
        )
        row = dict(row)
        if "configId" in row:
            row["id"] = row.pop("configId")
        if isinstance(row.get("options"), list):
            row["options"] = [
                {("group" if key == "groupId" else key): value for key, value in item.items()}
                for item in row["options"]
            ]
        rows.append(row)
    return rows


def _mode_option(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    return next((row for row in rows if row.get("category") == "mode" and row.get("type") == "select"), None)


def _modes(rows: list[dict[str, Any]]) -> dict[str, Any]:
    option = _mode_option(rows)
    if option is None:
        return {}
    choices = [
        choice
        for entry in option.get("options") or []
        for choice in (entry.get("options") or [entry])
    ]
    return {
        "currentModeId": option.get("currentValue"),
        "availableModes": [{"id": c.get("value"), "name": c.get("name")} for c in choices],
    }


def _mcp_servers(servers: list[Any]) -> list[dict[str, Any]]:
    rows = []
    for server in servers or []:
        row = server if isinstance(server, dict) else server.model_dump(
            mode="json", by_alias=True, exclude_none=True
        )
        rows.append({"type": "stdio", **row})
    return rows


class _Turn:
    """One prompt, finished only by the idle state that belongs to it."""

    def __init__(self) -> None:
        self.message_id: str | None = None
        self.echoes: set[str] = set()
        self.running = False
        self.cancel_sent = False
        self.early_idle: dict[str, Any] | None = None
        self.started = asyncio.Event()
        self.done: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()

    def acknowledged(self, message_id: str) -> None:
        self.message_id = message_id
        if self.early_idle is not None and message_id in self.echoes:
            self.finish(self.early_idle)

    def idle(self, update: dict[str, Any]) -> None:
        # An idle with no sign of this turn belongs to earlier work.
        if self.running or (self.cancel_sent and update.get("stopReason") == "cancelled"):
            self.finish(update)
        elif self.message_id in self.echoes:
            self.finish(update)
        elif self.message_id is None and self.echoes:
            self.early_idle = update

    def finish(self, update: dict[str, Any]) -> None:
        self.started.set()
        if not self.done.done():
            self.done.set_result(update)


class _Client:
    def __init__(self, owner: "V2Connection"):
        self.owner = owner

    async def session_update(self, session_id: str, update: Any, **_kwargs: Any) -> None:
        await self.owner.on_update(session_id, _dump(update))

    async def request_permission(
        self, session_id: str, title: str, options: list[Any], subject: Any = None, **_kwargs: Any
    ) -> dict[str, Any]:
        return await self.owner.on_permission(session_id, title, options, subject)


class V2Connection:
    """Strict v2 connection exposing the v1-shaped methods of ``acp``."""

    def __init__(self, runner: Any, input_stream: Any, output_stream: Any, **connection_kwargs: Any):
        self.runner = runner
        self._turn: _Turn | None = None
        self._cards: dict[str, dict[str, Any]] = {}
        self._texts: dict[tuple[str, str], str] = {}
        self._unnamed_permissions = 0
        self._connection = acp_v2.connect_to_agent(
            _Client(self), input_stream, output_stream, **connection_kwargs
        )

    async def initialize(self, name: str, version: str) -> dict[str, Any]:
        """Return the handshake with capabilities in the runner's v1 layout."""
        response = await self._connection.initialize(
            protocol_version=acp_v2.PROTOCOL_VERSION,
            info=acp_v2.schema.Implementation(name=name, version=version),
        )
        capabilities: dict[str, Any] = {}
        session = response.capabilities.session if response.capabilities else None
        if session is not None:
            # v2 makes resume and close part of session support; load is gone.
            capabilities["sessionCapabilities"] = {"resume": {}, "close": {}}
            if session.prompt is not None and session.prompt.image is not None:
                capabilities["promptCapabilities"] = {"image": True}
        return {"capabilities": capabilities, "meta": dict(response.field_meta or {})}

    def _opened(self, response: Any) -> SimpleNamespace:
        rows = config_rows(response.config_options)
        available_commands = getattr(response, "available_commands", None)
        if available_commands is not None:
            self.runner.available_commands = [_dump(command) for command in available_commands]
        return SimpleNamespace(
            sessionId=getattr(response, "session_id", None), config_options=rows, modes=_modes(rows)
        )

    async def new_session(self, cwd: str, mcp_servers: list[Any]) -> SimpleNamespace:
        return self._opened(await self._connection.new_session(cwd=cwd, mcp_servers=_mcp_servers(mcp_servers)))

    async def resume_session(
        self, session_id: str, cwd: str, mcp_servers: list[Any], replay_from: Any = None
    ) -> SimpleNamespace:
        return self._opened(await self._connection.resume_session(
            session_id=session_id, cwd=cwd, mcp_servers=_mcp_servers(mcp_servers), replay_from=replay_from,
        ))

    async def load_session(self, session_id: str, cwd: str, mcp_servers: list[Any]) -> SimpleNamespace:
        return await self.resume_session(
            session_id, cwd, mcp_servers, replay_from=acp_v2.schema.ReplayFromStartVariant()
        )

    async def set_config_option(self, config_id: str, session_id: str, value: str | bool) -> SimpleNamespace:
        response = await self._connection.set_config_option(config_id, session_id, value)
        return SimpleNamespace(config_options=config_rows(response.config_options))

    async def set_session_mode(self, session_id: str, mode_id: str) -> None:
        option = _mode_option(self.runner.config_options)
        if option is None:
            raise acp.RequestError.method_not_found("session/set_config_option")
        response = await self.set_config_option(option["id"], session_id, mode_id)
        self.runner.config_options = response.config_options
        self.runner.session_modes = _modes(response.config_options)

    async def prompt(self, session_id: str, prompt: list[Any]) -> SimpleNamespace:
        turn = self._turn = _Turn()
        self._cards, self._texts = {}, {}
        process = self.runner._process
        exited = asyncio.create_task(process.wait())
        try:
            response = await self._connection.prompt(
                session_id=session_id,
                prompt=[block.model_dump(mode="json", by_alias=True, exclude_none=True) for block in prompt],
            )
            turn.acknowledged(response.message_id)
            await self._require_state(turn, exited)
            await asyncio.wait({turn.done, exited}, return_when=asyncio.FIRST_COMPLETED)
            if not turn.done.done():
                raise ConnectionError("adapter exited before the turn finished")
            idle = turn.done.result()
        finally:
            exited.cancel()
            if self._turn is turn:
                self._turn = None
        usage = idle.get("usage")
        return SimpleNamespace(
            stopReason=idle.get("stopReason"),
            usage=acp_v2.schema.Usage.model_validate(usage) if usage else None,
        )

    async def _require_state(self, turn: _Turn, exited: asyncio.Task[Any]) -> None:
        """An acknowledged prompt must produce session state in bounded time."""
        started = asyncio.create_task(turn.started.wait())
        try:
            done, _ = await asyncio.wait(
                {started, turn.done, exited},
                timeout=getattr(self.runner, "state_timeout", DEFAULT_STATE_TIMEOUT),
                return_when=asyncio.FIRST_COMPLETED,
            )
        finally:
            started.cancel()
        if not done:
            from .acp_bridge import ACPError

            raise ACPError(
                f"{self.runner.profile.name}: ACP adapter protocol error (no session state after the prompt)"
            )

    async def cancel(self, session_id: str) -> None:
        if self._turn is not None:
            self._turn.cancel_sent = True
        await self._connection.cancel_session(session_id=session_id)

    async def ext_method(self, method: str, params: dict[str, Any]) -> Any:
        return await self._connection.send_extension_request(f"_{method}", params)

    async def close_session(self, session_id: str) -> None:
        await self._connection.close_session(session_id=session_id)

    async def close(self) -> None:
        if self._turn is not None and not self._turn.done.done():
            self._turn.done.set_exception(ConnectionError("Connection closed"))
            self._turn.done.exception()  # the waiter may already be gone
        await self._connection.close()

    async def _forward(self, session_id: str, payload: dict[str, Any]) -> None:
        await self.runner._session_update(session_id, _Wire(payload))

    async def on_update(self, session_id: str, update: dict[str, Any]) -> None:
        kind = update.get("sessionUpdate")
        turn = self._turn if session_id == self.runner.session_id else None
        if kind == "state_update":
            if turn is not None and not self.runner._replaying:
                if update.get("state") in {"running", "requires_action"}:
                    turn.running = True
                    turn.started.set()
                elif update.get("state") == "idle":
                    turn.idle(update)
        elif kind in {"user_message", "user_message_chunk"}:
            if turn is not None:
                turn.echoes.add(str(update.get("messageId")))
        elif kind in {"agent_message_chunk", "agent_thought_chunk"}:
            key = (kind, str(update.get("messageId")))
            content = update.get("content") or {}
            self._texts[key] = self._texts.get(key, "") + str(content.get("text", ""))
            await self._forward(session_id, update)
        elif kind in {"agent_message", "agent_thought"}:
            await self._full_message(session_id, f"{kind}_chunk", update)
        elif kind in {"tool_call_update", "tool_call_content_chunk"}:
            await self._tool(session_id, update)
        elif kind == "plan_update":
            plan = update.get("plan") or {}
            if plan.get("type") == "items":
                await self._forward(session_id, {"sessionUpdate": "plan", "entries": plan.get("entries") or []})
        elif kind == "plan_removed":
            await self._forward(session_id, {"sessionUpdate": "plan", "entries": []})
        elif kind == "config_option_update":
            await self._forward(session_id, {
                "sessionUpdate": kind, "configOptions": config_rows(update.get("configOptions")),
            })
        elif kind in _PASSED_UPDATES:
            await self._forward(session_id, update)

    async def _full_message(self, session_id: str, chunk_kind: str, update: dict[str, Any]) -> None:
        """A full message replaces what its chunks built; show only new text."""
        if "content" not in update:
            return
        message_id = str(update.get("messageId"))
        key = (chunk_kind, message_id)
        text = "".join(str(block.get("text", "")) for block in update.get("content") or [])
        shown = self._texts.get(key, "")
        self._texts[key] = text
        if text == shown:
            return
        if text.startswith(shown):
            await self._forward(session_id, {
                "sessionUpdate": chunk_kind, "messageId": message_id,
                "content": {"type": "text", "text": text[len(shown):]},
            })
        elif chunk_kind == "agent_message_chunk":
            await self._forward(session_id, {
                "sessionUpdate": "agent_message_replace", "messageId": message_id, "text": text,
            })

    async def _tool(self, session_id: str, update: dict[str, Any]) -> None:
        tool_id = str(update.get("toolCallId"))
        first = tool_id not in self._cards
        card = self._cards.setdefault(tool_id, {"toolCallId": tool_id})
        if update["sessionUpdate"] == "tool_call_content_chunk":
            card["content"] = [*(card.get("content") or []), update.get("content")]
        else:
            for key, value in update.items():
                # Absent leaves a field alone; an explicit null clears it.
                if value is None:
                    value = [] if key in {"content", "locations"} else ""
                card[key] = value
        card["sessionUpdate"] = "tool_call" if first else "tool_call_update"
        await self._forward(session_id, dict(card))

    async def on_permission(
        self, session_id: str, title: str, options: list[Any], subject: Any
    ) -> dict[str, Any]:
        cancelled = {"outcome": {"outcome": "cancelled"}}
        offered = [row for row in map(_dump, options) if row.get("kind") in _OPTION_KINDS]
        kind = getattr(subject, "type", None)
        if not offered or self._turn is None:
            return cancelled
        if kind == "tool_call":
            call = subject.tool_call.model_dump(mode="json", by_alias=True, exclude_none=True)
            tool = {**self._cards.get(call["toolCallId"], {}), **call}
            tool.setdefault("title", title)
        elif kind == "command":
            self._unnamed_permissions += 1
            tool = {
                "toolCallId": subject.tool_call_id or f"permission-{self._unnamed_permissions}",
                "kind": "execute", "title": title,
                "rawInput": {"command": subject.command, "cwd": subject.cwd},
            }
        else:
            return cancelled
        response = await self.runner._request_permission(
            session_id, _Wire(tool), [_Wire(row) for row in offered]
        )
        outcome = response.outcome
        if isinstance(outcome, AllowedOutcome):
            selected = outcome.option_id
            if any(row.get("optionId") == selected for row in offered):
                return {"outcome": {"outcome": "selected", "optionId": selected}}
        return cancelled
