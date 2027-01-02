"""Kollab as an ACP v2 agent, backed by the existing headless daemon.

Owned sessions stop their daemon on EOF. Attached sessions only detach. Each
prompt and cancel carries an owner request ID through the daemon's turn queue.
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import difflib
import json
import logging
import os
import sys
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from acp.exceptions import RequestError
from acp.experimental import v2 as acp_v2
from acp.experimental.negotiation import AgentProtocolRouter
from acp.schema import (
    AgentCapabilities,
    AgentMessageChunk,
    AgentPlanUpdate,
    AgentThoughtChunk,
    AllowedOutcome,
    CloseSessionResponse,
    DeniedOutcome,
    Implementation,
    InitializeResponse,
    LoadSessionResponse,
    NewSessionResponse,
    PermissionOption,
    PromptResponse,
    RequestPermissionResponse,
    ResumeSessionResponse,
    SessionInfoUpdate,
    SessionMode,
    SessionModeState,
    SessionNotification,
    SetSessionModeResponse,
    TextContentBlock,
    ToolCallProgress,
    ToolCallStart,
    ToolCallUpdate,
    UsageUpdate,
    UserMessageChunk,
)

from .acp_stdio import acp_streams, isolated_stdout
from .llm.acp_state import ACPClientSessionStore
from .state.interface import ACP_CONVERSATION_BUSY, ACP_HARNESS_UNAVAILABLE
from .version import __version__

logger = logging.getLogger(__name__)
_PERMISSION_RESPONSE_RPC_METHOD = "permission.respond_owned"


@dataclass
class ClientSession:
    id: str
    engine: Any
    workspace: str
    attached: bool
    requests: list[str] = field(default_factory=list)
    permission_tasks: dict[tuple[str, str, str], asyncio.Task] = field(default_factory=dict)
    # v2 turns: each task with the future that settles once its prompt is accepted or refused.
    turns: dict[asyncio.Task, asyncio.Future] = field(default_factory=dict)
    turn_lock: asyncio.Lock = field(default_factory=asyncio.Lock)


@dataclass
class _ToolCallIds:
    """Scope wire IDs to an invocation without changing daemon/history IDs."""

    session_id: str
    scope: str
    active: dict[str, str] = field(default_factory=dict)
    counts: dict[str, int] = field(default_factory=dict)
    started: set[str] = field(default_factory=set)
    completed: set[str] = field(default_factory=set)

    def resolve(self, source_id: str, *, start: bool = False,
                permission: bool = False, complete: bool = False) -> str:
        if (source_id not in self.active or (start and source_id in self.started)
                or (permission and source_id in self.completed)):
            self.counts[source_id] = self.counts.get(source_id, 0) + 1
            key = json.dumps(["kollab-acp-tool", self.session_id, self.scope,
                              source_id, self.counts[source_id]], separators=(",", ":"))
            self.active[source_id] = uuid.uuid5(uuid.NAMESPACE_URL, key).hex
            self.started.discard(source_id)
            self.completed.discard(source_id)
        if start:
            # A permission or progress update may precede the initial start.
            self.started.add(source_id)
        if complete:
            self.completed.add(source_id)
        return self.active[source_id]


class KollabACPAgent:
    def __init__(self, *, attach: str | None = None, profile: str | None = None):
        self.attach = attach
        self.profile = profile
        self.sessions: dict[str, ClientSession] = {}
        self.connection: Any = None
        self.initialized = False
        self.saved = ACPClientSessionStore()
        self.restoring: set[str] = set()
        self.attaching = False

    def on_connect(self, connection: Any) -> None:
        self.connection = connection

    async def initialize(self, protocol_version: int, **kwargs: Any) -> InitializeResponse:
        self.initialized = True
        return InitializeResponse(
            protocolVersion=1,
            agentInfo=Implementation(name="kollab", version=__version__),
            agentCapabilities=AgentCapabilities(
                loadSession=not bool(self.attach),
                sessionCapabilities={"close": {}} if self.attach else {"resume": {}, "close": {}},
            ),
        )

    def _session(self, session_id: str) -> ClientSession:
        if session_id in self.restoring:
            raise RequestError.invalid_params({"reason": "session restoration is already in progress"})
        session = self.sessions.get(session_id)
        if session is None:
            raise RequestError.invalid_params({"sessionId": session_id})
        return session

    @staticmethod
    def _modes(current: str = "confirm_all") -> SessionModeState:
        return SessionModeState(currentModeId=current, availableModes=[
            SessionMode(id="confirm_all", name="Confirm All"),
            SessionMode(id="default", name="Default"),
            SessionMode(id="auto_approve_edits", name="Approve Edits"),
            SessionMode(id="trust_all", name="Trust All"),
        ])

    async def new_session(self, cwd: str, mcp_servers: list[Any] | None = None, **kwargs: Any) -> NewSessionResponse:
        session = await self._create_session(cwd, mcp_servers)
        try:
            await self._save(session)
            return NewSessionResponse(sessionId=session.id,
                                      modes=None if self.attach else self._modes())
        except BaseException:
            with contextlib.suppress(BaseException):
                await self._shutdown_session(session)
            raise

    async def _create_session(self, cwd: str, mcp_servers: list[Any] | None) -> ClientSession:
        if not self.initialized:
            raise RequestError.invalid_params({"reason": "initialize is required"})
        workspace = os.path.realpath(cwd)
        if not os.path.isabs(cwd) or not Path(workspace).is_dir():
            raise RequestError.invalid_params({"cwd": cwd})
        from kollabor_engine.session import EngineSession
        session_id = uuid.uuid4().hex
        if self.attach:
            if self.sessions or self.attaching:
                raise RequestError.invalid_params({"reason": "one attached session per connection"})
            from kollabor_engine.hub_bridge import HubBridge
            candidates = [row for row in HubBridge().discover_sessions(use_cache=False)
                          if row.get("identity") == self.attach
                          and os.path.realpath(str(row.get("workspace") or "")) == workspace
                          and not row.get("device")]
            if len(candidates) != 1:
                raise RequestError.invalid_params({"reason": "attach needs one matching local agent",
                    "candidates": [{"identity": row.get("identity"), "workspace": row.get("workspace")}
                                   for row in HubBridge().discover_sessions()]})
            self.attaching = True
            try:
                engine = await EngineSession.adopt(candidates[0])
            finally:
                self.attaching = False
        else:
            engine = EngineSession(session_id, profile=self.profile, workspace=workspace,
                                   approval_mode="", identity=f"acp-{session_id[:8]}",
                                   stop_on_owner_exit=True)
        session = ClientSession(session_id, engine, workspace, bool(self.attach))
        self.sessions[session_id] = session
        try:
            if self.attach:
                if mcp_servers:
                    print("kollab acp: client MCP servers are ignored for an attached daemon: " +
                          ", ".join(str(getattr(server, "name", "server")) for server in mcp_servers), file=sys.stderr)
            else:
                await engine.initialize()
                await engine.daemon.rpc.call("state.acp_mode", {"mode": "confirm_all"})
                engine.approval_mode = "confirm_all"
                if mcp_servers:
                    await engine.daemon.rpc.call("state.acp_configure_mcp", {"servers": [
                        server.model_dump(by_alias=True) if hasattr(server, "model_dump") else server
                        for server in mcp_servers
                    ]})
            return session
        except BaseException:
            with contextlib.suppress(BaseException):
                await self._shutdown_session(session)
            raise

    async def load_session(self, cwd: str, session_id: str, mcp_servers=None, **kwargs: Any) -> LoadSessionResponse:
        if self.attach:
            raise RequestError.method_not_found("session/load")
        if session_id in self.sessions:
            session = self._session(session_id)
            if session.workspace != os.path.realpath(cwd):
                raise RequestError.invalid_params({"reason": "workspace differs"})
            await self._replay_history(session)
            return LoadSessionResponse(modes=self._modes(session.engine.approval_mode))
        # ACP IDs are stable opaque handles; private local state maps them to
        # native conversation IDs in this workspace.
        session = await self._restore_session(cwd, session_id, mcp_servers, replay=True)
        return LoadSessionResponse(modes=self._modes(session.engine.approval_mode))

    async def _restore_session(self, cwd: str, session_id: str, mcp_servers,
                               *, replay: bool = False) -> ClientSession:
        if session_id in self.restoring:
            raise RequestError.invalid_params({"reason": "session restoration is already in progress"})
        conversation = self.saved.load(session_id, cwd)
        if not conversation:
            raise RequestError.resource_not_found(session_id)
        self.restoring.add(session_id)
        session = None
        try:
            session = await self._create_session(cwd, mcp_servers)
            try:
                await session.engine.state.resume_conversation(conversation)
            except ValueError as exc:
                message = str(exc)
                if message.startswith("failed to load session "):
                    raise RequestError.resource_not_found(session_id) from exc
                if message in {ACP_CONVERSATION_BUSY, ACP_HARNESS_UNAVAILABLE}:
                    raise RequestError(-32603, message) from exc
                raise RequestError(-32603, "Conversation resume failed; retry or check daemon status") from exc
            except Exception as exc:
                raise RequestError(-32603, "Conversation resume failed; retry or check daemon status") from exc
            self.sessions.pop(session.id, None)
            session.id = session_id
            self.sessions[session_id] = session
            if replay:
                await self._replay_history(session)
            await self._save(session)
            return session
        except BaseException:
            if session is not None:
                with contextlib.suppress(BaseException):
                    await self._shutdown_session(session)
            raise
        finally:
            self.restoring.discard(session_id)

    async def _replay_history(self, session: ClientSession) -> None:
        history = await session.engine.refresh_history()
        # Native and display-only tool histories use separate result rows.
        # A reused tool ID belongs to the immediately preceding assistant block,
        # never an earlier turn that happened to use the same ID.
        results: dict[int, dict[str, dict[str, Any]]] = {}
        owner = None
        for index, message in enumerate(history):
            if message.get("role") == "assistant":
                owner = index
            elif message.get("role") == "tool" and owner is not None:
                tool_id = (message.get("metadata") or {}).get("tool_call_id")
                if tool_id:
                    results.setdefault(owner, {})[str(tool_id)] = message
        for index, message in enumerate(history):
            role = message.get("role")
            metadata = message.get("metadata") or {}
            # The saved assistant block owns these invocations. Replaying the
            # unchanged history reuses its IDs, including after a new backend.
            tool_ids = _ToolCallIds(session.id, f"replay:{index}")
            updates = metadata.get("acp_updates") or []
            if role == "assistant" and updates:
                for update in updates:
                    if update.get("kind") == "text":
                        await self._text(session.id, str(update.get("text") or ""))
                        continue
                    payload = update.get("payload") or {}
                    if payload.get("sessionUpdate"):
                        await self._wire_update(session.id, payload, tool_ids=tool_ids)
                continue
            content = message.get("content") or ""
            if isinstance(content, list):
                content = "".join(str(block.get("text") or "") for block in content if isinstance(block, dict))
            if role == "assistant":
                thought = message.get("thinking") or metadata.get("thinking") or ""
                if isinstance(thought, list):
                    thought = "".join(str(part) for part in thought)
                if thought:
                    await self.connection.session_update(session.id, AgentThoughtChunk(
                        sessionUpdate="agent_thought_chunk", content=TextContentBlock(type="text", text=str(thought))))
                for tool in metadata.get("tool_calls") or []:
                    source_id = str(tool.get("id") or tool.get("tool_call_id") or "")
                    tool_id = tool_ids.resolve(source_id, start=True)
                    function = tool.get("function") or {}
                    name = tool.get("name") or function.get("name")
                    input_value = tool.get("input", function.get("arguments", {}))
                    if isinstance(input_value, str):
                        with contextlib.suppress(json.JSONDecodeError):
                            input_value = json.loads(input_value)
                    tool_type = tool.get("type")
                    if not tool_type or tool_type == "function":
                        tool_type = str(name or "").replace("-", "_")
                    await self.connection.session_update(session.id, self._tool_start({
                        "tool_id": tool_id, "tool_name": name,
                        "tool_type": tool_type, "input": input_value,
                    }))
                    result = results.get(index, {}).get(source_id)
                    if result is not None:
                        result_metadata = result.get("metadata") or {}
                        await self.connection.session_update(session.id, self._tool_result({
                            "tool_id": tool_id, "output": result.get("content"),
                            "success": not bool(result_metadata.get("is_error")), "metadata": result_metadata,
                        }))
                    elif "result" in tool or tool.get("status") in {"completed", "failed"}:
                        await self.connection.session_update(session.id, self._tool_result({
                            "tool_id": tool_id, "output": tool.get("result"),
                            "success": tool.get("status") != "failed" and not bool(tool.get("is_error")),
                            "metadata": tool.get("metadata") or {},
                        }))
                if content:
                    await self._text(session.id, str(content))
            elif role == "user" and content:
                await self.connection.session_update(session.id, UserMessageChunk(
                    sessionUpdate="user_message_chunk", content=TextContentBlock(type="text", text=str(content))))

    async def _wire_update(self, session_id: str, update: dict[str, Any],
                           *, tool_ids: _ToolCallIds) -> None:
        kind = update.get("sessionUpdate")
        if kind in {"tool_call", "tool_call_update"}:
            source_id = str(update.get("toolCallId") or "")
            update = dict(update, toolCallId=tool_ids.resolve(
                source_id, start=kind == "tool_call",
                complete=update.get("status") in {"completed", "failed"},
            ))
        notification = SessionNotification.model_validate({"sessionId": session_id, "update": update})
        await self.connection.session_update(session_id, notification.update)

    async def resume_session(self, cwd: str, session_id: str, mcp_servers=None, **kwargs: Any) -> ResumeSessionResponse:
        if session_id in self.sessions:
            if self._session(session_id).workspace != os.path.realpath(cwd):
                raise RequestError.invalid_params({"reason": "workspace differs"})
            return ResumeSessionResponse(
                modes=None if self.attach else self._modes(self._session(session_id).engine.approval_mode)
            )
        # Resume suppresses replay; load is the explicit replaying operation.
        if self.attach:
            raise RequestError.invalid_params({"reason": "attached session is not owned by this connection"})
        session = await self._restore_session(cwd, session_id, mcp_servers)
        return ResumeSessionResponse(modes=self._modes(session.engine.approval_mode))

    async def set_session_mode(self, session_id: str, mode_id: str, **kwargs: Any) -> SetSessionModeResponse:
        session = self._session(session_id)
        if session.attached:
            raise RequestError.invalid_params({"reason": "change an attached daemon's mode in Kollab"})
        if mode_id not in {"confirm_all", "default", "auto_approve_edits", "trust_all"}:
            raise RequestError.invalid_params({"modeId": mode_id})
        await session.engine.daemon.rpc.call("state.acp_mode", {"mode": mode_id})
        session.engine.approval_mode = mode_id
        return SetSessionModeResponse()

    async def prompt(self, session_id: str, prompt: list[Any], *, accepted: Any = None,
                     **kwargs: Any) -> PromptResponse:
        """Run one turn to its end; *accepted* is awaited once its message is in the conversation."""
        session = self._session(session_id)
        if any(getattr(block, "type", "text") != "text" for block in prompt):
            raise RequestError.invalid_params({"reason": "Kollab ACP prompts currently accept text"})
        text = "".join(str(getattr(block, "text", "")) for block in prompt)
        if not text.strip():
            raise RequestError.invalid_params({"reason": "prompt is empty"})
        request_id = f"acp-client-{uuid.uuid4().hex}"
        # Client requests are unique across queued turns and process restarts.
        # Replay uses a separate scope so restored source IDs cannot collide.
        tool_ids = _ToolCallIds(session.id, f"live:{request_id}")
        session.requests.append(request_id)
        events = session.engine.subscribe()
        streamed = False
        completed = False
        try:
            result = await session.engine.daemon.rpc.call("state.acp_submit", {
                "message": text, "request_id": request_id,
            })
            if not result.get("accepted"):
                raise RequestError.invalid_params({"reason": result.get("reason") or "turn was refused"})
            while True:
                event = await events.get()
                if event.get("type") == "daemon_closed":
                    raise RequestError.internal_error({"reason": "daemon closed during this turn"})
                if event.get("request_id") != request_id:
                    continue
                kind = event.get("type")
                # The daemon queues a message behind another client's turn; its first event says the turn began,
                # except the one that drops it from the queue.
                if accepted is not None and not (kind == "turn_complete" and event.get("queued")):
                    await accepted()
                    accepted = None
                if event.get("acp_passthrough"):
                    continue
                if kind == "token":
                    streamed = True
                    await self._text(session_id, event.get("text") or "")
                elif kind == "response" and not streamed:
                    await self._text(session_id, event.get("text") or "")
                elif kind in {"thinking", "thought"}:
                    await self.connection.session_update(session_id, AgentThoughtChunk(
                        sessionUpdate="agent_thought_chunk",
                        content=TextContentBlock(type="text", text=str(event.get("text") or "")),
                    ))
                elif kind == "tool_start":
                    wire_id = tool_ids.resolve(str(event.get("tool_id") or ""), start=True)
                    await self.connection.session_update(session_id, self._tool_start(dict(event, tool_id=wire_id)))
                elif kind == "tool_result":
                    wire_id = tool_ids.resolve(str(event.get("tool_id") or ""), complete=True)
                    await self.connection.session_update(session_id, self._tool_result(dict(event, tool_id=wire_id)))
                elif kind == "permission_request":
                    tool_id = str(event.get("tool_id") or "")
                    wire_id = tool_ids.resolve(tool_id, permission=True)
                    details = event.get("details") if isinstance(event.get("details"), dict) else {}
                    permission_id = str(event.get("permission_id") or details.get("permission_id") or "")
                    task = asyncio.create_task(self._permission(session, event, wire_tool_id=wire_id))
                    session.permission_tasks[(request_id, tool_id, permission_id)] = task
                elif kind in {"permission_granted", "permission_denied", "permission_cancelled"}:
                    tool_id = str(event.get("tool_id") or "")
                    permission_id = str(event.get("permission_id") or "")
                    task = (
                        session.permission_tasks.pop((request_id, tool_id, permission_id), None)
                        if permission_id
                        else None
                    )
                    if task and not task.done():
                        task.cancel()
                elif kind == "acp_update":
                    await self._wire_update(session_id, event["update"], tool_ids=tool_ids)
                elif kind == "usage_update":
                    await self._wire_update(session_id, event["payload"], tool_ids=tool_ids)
                elif kind == "turn_complete":
                    completed = True
                    await self._save(session)
                    reason = str(event.get("stop_reason") or "end_turn").lower()
                    reason = {"stop": "end_turn", "completed": "end_turn",
                              "tool_calls": "end_turn", "tool_use": "end_turn",
                              "length": "max_tokens", "max_output_tokens": "max_tokens",
                              "spend_limit": "max_turn_requests",
                              "content_filter": "refusal", "safety": "refusal"}.get(reason, reason)
                    if reason not in {"end_turn", "max_tokens", "max_turn_requests", "refusal", "cancelled"}:
                        raise RequestError.internal_error({"reason": event.get("error") or reason})
                    return PromptResponse(stopReason=reason)
        finally:
            if not completed:
                with contextlib.suppress(Exception):
                    await session.engine.daemon.rpc.call("state.acp_cancel", {"request_id": request_id})
            session.engine.unsubscribe(events)
            if request_id in session.requests:
                session.requests.remove(request_id)
            pending = [
                session.permission_tasks.pop(key)
                for key in tuple(session.permission_tasks)
                if key[0] == request_id
            ]
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)

    async def _save(self, session: ClientSession) -> None:
        if session.attached:
            return
        snapshot = await session.engine.state.get_conversation()
        native_id = getattr(snapshot, "session_id", "")
        if native_id:
            self.saved.save(session.id, session.workspace, native_id)

    async def _text(self, session_id: str, text: str) -> None:
        await self.connection.session_update(session_id, AgentMessageChunk(
            sessionUpdate="agent_message_chunk", content=TextContentBlock(type="text", text=str(text))))

    @staticmethod
    def _tool_start(event: dict[str, Any]) -> ToolCallStart:
        tool_type = str(event.get("tool_type") or "")
        kind = "execute" if tool_type == "terminal" else (
            "read" if tool_type in {"file_read", "file_grep"} else
            "delete" if tool_type in {"file_delete", "file_rmdir"} else
            "move" if tool_type == "file_move" else
            "edit" if tool_type.startswith("file_") else "other")
        return ToolCallStart(sessionUpdate="tool_call", toolCallId=str(event.get("tool_id") or uuid.uuid4().hex),
            title=str(event.get("tool_name") or event.get("tool_type") or "Tool"), kind=kind,
            status="in_progress", rawInput=event.get("input") or {})

    @staticmethod
    def _tool_result(event: dict[str, Any]) -> ToolCallProgress:
        content = [{
            "type": "content",
            "content": {"type": "text", "text": str(event.get("output") or event.get("error") or "")},
        }]
        diffs = (event.get("metadata") or {}).get("diffs", [])
        for diff in diffs:
            if isinstance(diff, dict) and diff.get("path"):
                content.append({"type": "diff", "path": diff["path"],
                                "oldText": diff.get("old_text"), "newText": diff.get("new_text", "")})
        return ToolCallProgress(sessionUpdate="tool_call_update", toolCallId=str(event.get("tool_id") or ""),
                              status="completed" if event.get("success") else "failed",
                              content=content, rawOutput=event.get("output"))

    async def _permission(self, session: ClientSession, event: dict[str, Any],
                          *, wire_tool_id: str | None = None) -> None:
        tool_id = str(event.get("tool_id") or "")
        details = event.get("details") or {}
        if not isinstance(details, dict):
            details = {}
        permission_id = str(event.get("permission_id") or details.get("permission_id") or "")
        request_id = str(event.get("request_id") or "")

        async def respond(payload: dict[str, Any]) -> bool:
            if not tool_id or not permission_id:
                await self._text(
                    session.id,
                    "Cannot safely answer this permission prompt because its owner identity is missing. "
                    "Update and reload Kollab.",
                )
                if request_id:
                    with contextlib.suppress(Exception):
                        await session.engine.daemon.rpc.call("state.acp_cancel", {"request_id": request_id})
                return False
            try:
                result = await session.engine.daemon.rpc.call(
                    _PERMISSION_RESPONSE_RPC_METHOD,
                    {"tool_id": tool_id, "permission_id": permission_id, **payload},
                )
            except Exception as exc:
                logger.warning("ACP permission response failed for %s: %s", tool_id, exc)
                await self._text(
                    session.id,
                    "Permission response could not reach the running agent. "
                    "Update or restart Kollab, then try again.",
                )
                if request_id:
                    with contextlib.suppress(Exception):
                        await session.engine.daemon.rpc.call("state.acp_cancel", {"request_id": request_id})
                return False
            if isinstance(result, dict) and result.get("ok") is True:
                return True
            logger.warning("ACP permission response rejected for %s: %s", tool_id, result)
            await self._text(
                session.id,
                "Permission response was rejected as stale or unsupported. "
                "Reload the session before answering again.",
            )
            if request_id:
                with contextlib.suppress(Exception):
                    await session.engine.daemon.rpc.call("state.acp_cancel", {"request_id": request_id})
            return False

        options = [PermissionOption(optionId="once", name="Allow Once", kind="allow_once"),
                   PermissionOption(optionId="deny", name="Deny Once", kind="reject_once")]
        if not session.attached:
            options.append(PermissionOption(
                optionId="session",
                name=f"Allow {event.get('tool_name') or 'this operation'} for this session",
                kind="allow_always",
            ))
        vendor_options = details.get("acp_options") or []
        vendor_request = details.get("source") == "acp" or "acp_options" in details
        if vendor_request:
            options = [PermissionOption.model_validate(option) for option in vendor_options
                       if not session.attached or option.get("kind") not in {"allow_always", "reject_always"}]
            if not options:
                await respond({"control": "CANCEL"})
                return
        try:
            response = await asyncio.wait_for(self.connection.request_permission(
                session_id=session.id, tool_call=ToolCallUpdate(toolCallId=wire_tool_id or tool_id,
                    title=str(event.get("tool_name") or "Tool permission"), status="pending",
                    rawInput=event.get("input") or {}),
                options=options,
            ), timeout=300)
            outcome = response.outcome
            selection = getattr(outcome, "optionId", None)
            if selection not in {option.optionId for option in options}:
                payload = {"control": "CANCEL"}
            elif vendor_request:
                payload = {"option_id": selection}
            else:
                control = {"once": "APPROVE_ONCE", "deny": "DENY", "session": "APPROVE_SESSION"}[selection]
                payload = {"control": control}
            await respond(payload)
        except asyncio.TimeoutError:
            await respond({"control": "DENY"})

    async def cancel(self, session_id: str, **kwargs: Any) -> None:
        session = self._session(session_id)
        if session.requests:
            await session.engine.daemon.rpc.call("state.acp_cancel", {"request_id": session.requests[0]})

    async def close_session(self, session_id: str, **kwargs: Any) -> CloseSessionResponse:
        session = self._session(session_id)
        first_error = None
        turns = dict(session.turns)
        for task, inserted in turns.items():
            inserted.cancel()
            task.cancel()
        try:
            await asyncio.gather(*turns, return_exceptions=True)
        except BaseException as exc:
            first_error = exc
        for request_id in tuple(session.requests):
            try:
                await session.engine.daemon.rpc.call("state.acp_cancel", {"request_id": request_id})
            except BaseException as exc:
                first_error = first_error or exc
        try:
            await self._save(session)
        except BaseException as exc:
            first_error = first_error or exc
        pending = list(session.permission_tasks.values())
        session.permission_tasks.clear()
        for task in pending:
            task.cancel()
        try:
            await asyncio.gather(*pending, return_exceptions=True)
        except BaseException as exc:
            first_error = first_error or exc
        try:
            await self._shutdown_session(session)
        except BaseException as exc:
            first_error = first_error or exc
        if first_error is not None:
            raise first_error
        return CloseSessionResponse()

    async def _shutdown_session(self, session: ClientSession) -> None:
        # Shield owned teardown from request cancellation, while retaining any
        # interruption for the caller. Failed teardown remains registered for EOF.
        task = asyncio.create_task(session.engine.shutdown())
        first_error = None
        while not task.done():
            try:
                await asyncio.shield(task)
            except (asyncio.CancelledError, Exception) as exc:
                first_error = first_error or exc
        try:
            task.result()
        except BaseException as exc:
            first_error = first_error or exc
        else:
            if self.sessions.get(session.id) is session:
                self.sessions.pop(session.id, None)
        if first_error is not None:
            raise first_error

    async def ext_method(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        raise RequestError.method_not_found(method)

    async def ext_notification(self, method: str, params: dict[str, Any]) -> None:
        return None

    async def shutdown(self) -> None:
        first_error = None
        for session in tuple(self.sessions.values()):
            try:
                if session.id in self.restoring:
                    await self._shutdown_session(session)
                else:
                    await self.close_session(session.id)
            except BaseException as exc:
                first_error = first_error or exc
        if first_error is not None:
            raise first_error


class _ACPServerV2Connection:
    """Translate the existing session engine's updates into ACP v2 shapes."""

    def __init__(self, connection: Any):
        self.connection = connection
        self.agent_message_ids: dict[str, str] = {}

    def begin_prompt(self, session_id: str) -> None:
        self.agent_message_ids[session_id] = uuid.uuid4().hex

    async def session_update(self, session_id: str, update: Any) -> None:
        if isinstance(update, SessionNotification):
            update = update.update
        if isinstance(update, AgentMessageChunk):
            content = acp_v2.schema.TextContentBlock(
                type="text", text=update.content.text
            )
            converted = acp_v2.schema.AgentMessageChunk(
                message_id=self.agent_message_ids.setdefault(session_id, uuid.uuid4().hex),
                content=content,
            )
        elif isinstance(update, AgentThoughtChunk):
            content = acp_v2.schema.TextContentBlock(
                type="text", text=update.content.text
            )
            converted = acp_v2.schema.AgentThoughtChunk(
                message_id=self.agent_message_ids.setdefault(session_id, uuid.uuid4().hex),
                content=content,
            )
        elif isinstance(update, UserMessageChunk):
            content = acp_v2.schema.TextContentBlock(
                type="text", text=update.content.text
            )
            converted = acp_v2.schema.UserMessageChunk(
                message_id=uuid.uuid4().hex, content=content
            )
        elif isinstance(update, ToolCallStart):
            payload = update.model_dump(mode="json", by_alias=True, exclude_none=True)
            payload["sessionUpdate"] = "tool_call_update"
            converted = acp_v2.schema.SessionToolCallUpdate.model_validate(payload)
        elif isinstance(update, ToolCallProgress):
            payload = update.model_dump(mode="json", by_alias=True, exclude_none=True)
            payload.pop("sessionUpdate", None)
            content = payload.pop("content", None) or []
            tool_call_id = str(payload["toolCallId"])
            if len(payload) > 1:
                await self.connection.session_update(
                    session_id,
                    acp_v2.schema.SessionToolCallUpdate.model_validate(payload),
                )
            for item in content:
                converted_content = self._tool_content(item)
                await self.connection.session_update(
                    session_id,
                    acp_v2.schema.ToolCallContentChunkUpdate(
                        tool_call_id=tool_call_id,
                        content=converted_content,
                    ),
                )
            return
        elif isinstance(update, UsageUpdate):
            converted = acp_v2.schema.UsageUpdate.model_validate(
                update.model_dump(mode="json", by_alias=True, exclude_none=True)
            )
        elif isinstance(update, SessionInfoUpdate):
            # exclude_unset, not exclude_none: an explicit null clears the title.
            converted = acp_v2.schema.SessionInfoUpdate.model_validate(
                update.model_dump(mode="json", by_alias=True, exclude_unset=True)
            )
        elif isinstance(update, AgentPlanUpdate):
            payload = update.model_dump(mode="json", by_alias=True, exclude_none=True)
            # v1 has one plan per session and always sends it whole.
            converted = acp_v2.schema.SessionPlanUpdate.model_validate({
                "plan": {"type": "items", "planId": "plan", "entries": payload["entries"]},
            })
        else:
            # An update v2 has no shape for (a mode change, for one) is left out; it must not end the turn.
            logger.warning("ACP v2 has no update for %s; not sent to the editor", type(update).__name__)
            return
        await self.connection.session_update(session_id, converted)

    @staticmethod
    def _tool_content(item: Any) -> Any:
        payload = (
            item.model_dump(mode="json", by_alias=True, exclude_none=True)
            if hasattr(item, "model_dump")
            else dict(item)
        )
        if payload.get("type") == "diff" and "path" in payload:
            old_text = payload.pop("oldText", None)
            new_text = payload.pop("newText", None)
            path = payload["path"]
            if old_text is None:
                change = {"operation": "add", "path": path}
            elif new_text is None:
                change = {"operation": "delete", "path": path}
            else:
                change = {"operation": "modify", "path": path}
            patch_lines = []
            for line in difflib.unified_diff(
                (old_text or "").splitlines(keepends=True),
                (new_text or "").splitlines(keepends=True),
                fromfile=f"a/{path}",
                tofile=f"b/{path}",
            ):
                patch_lines.append(line)
                if line.startswith((" ", "+", "-")) and not line.endswith(("\n", "\r")):
                    patch_lines.append("\n\\ No newline at end of file\n")
            patch_text = "".join(patch_lines)
            return acp_v2.schema.DiffToolCallContent(
                changes=[change],
                patch=(
                    acp_v2.schema.DiffPatch(format="git_patch", text=patch_text)
                    if patch_text
                    else None
                ),
            )
        if payload.get("type") == "diff":
            return acp_v2.schema.DiffToolCallContent.model_validate(payload)
        if payload.get("type") == "content":
            return acp_v2.schema.ContentToolCallContent.model_validate(payload)
        if payload.get("type") == "terminal":
            return acp_v2.schema.TerminalToolCallContent.model_validate(payload)
        return acp_v2.schema.OtherToolCallContent.model_validate(payload)

    async def request_permission(
        self,
        *,
        session_id: str,
        tool_call: Any,
        options: list[Any],
    ) -> RequestPermissionResponse:
        tool_payload = tool_call.model_dump(mode="json", by_alias=True, exclude_none=True)
        tool_payload.pop("sessionUpdate", None)
        subject = acp_v2.schema.ToolCallPermissionSubjectVariant(
            tool_call=acp_v2.schema.ToolCallUpdate.model_validate(tool_payload)
        )
        response = await self.connection.request_permission(
            session_id=session_id,
            title=tool_payload.get("title") or "Tool permission",
            options=[
                acp_v2.schema.PermissionOption.model_validate(
                    option.model_dump(mode="json", by_alias=True, exclude_none=True)
                )
                for option in options
            ],
            subject=subject,
        )
        outcome = response.outcome
        option_id = getattr(outcome, "option_id", None)
        if getattr(outcome, "outcome", None) == "selected" and option_id is not None:
            return RequestPermissionResponse(
                outcome=AllowedOutcome(optionId=option_id, outcome="selected")
            )
        return RequestPermissionResponse(outcome=DeniedOutcome(outcome="cancelled"))


class _KollabACPAgentV2:
    """ACP v2 wire adapter for the existing inbound session implementation."""

    def __init__(self, agent: KollabACPAgent):
        self.agent = agent
        self.connection: _ACPServerV2Connection | None = None

    def on_connect(self, connection: Any) -> None:
        self.connection = _ACPServerV2Connection(connection)
        self.agent.on_connect(self.connection)

    async def initialize(self, protocol_version: int, **kwargs: Any) -> Any:
        await self.agent.initialize(acp_v2.PROTOCOL_VERSION)
        return acp_v2.schema.InitializeResponse(
            protocol_version=acp_v2.PROTOCOL_VERSION,
            info=acp_v2.schema.Implementation(name="kollab", version=__version__),
            capabilities=acp_v2.schema.AgentCapabilities(
                session=acp_v2.schema.SessionCapabilities()
            ),
        )

    async def new_session(self, cwd: str, mcp_servers=None, **kwargs: Any) -> Any:
        response = await self.agent.new_session(cwd, mcp_servers, **kwargs)
        session = self.agent._session(response.sessionId)
        return acp_v2.schema.NewSessionResponse(
            session_id=response.sessionId,
            config_options=self._config_options(session),
        )

    async def resume_session(
        self,
        session_id: str,
        cwd: str,
        mcp_servers=None,
        replay_from: Any = None,
        **kwargs: Any,
    ) -> Any:
        if replay_from is None:
            await self.agent.resume_session(cwd, session_id, mcp_servers, **kwargs)
        elif isinstance(replay_from, acp_v2.schema.ReplayFromStartVariant):
            await self.agent.load_session(cwd, session_id, mcp_servers, **kwargs)
        else:
            raise RequestError.invalid_params({"replayFrom": "only replay from start is supported"})
        session = self.agent._session(session_id)
        return acp_v2.schema.ResumeSessionResponse(config_options=self._config_options(session))

    async def set_config_option(
        self,
        config_id: str,
        session_id: str,
        value: Any,
        **kwargs: Any,
    ) -> Any:
        if config_id != "mode" or not isinstance(value, str):
            raise RequestError.invalid_params({"configId": config_id, "value": value})
        await self.agent.set_session_mode(session_id, value, **kwargs)
        return acp_v2.schema.SetSessionConfigOptionResponse(
            config_options=self._config_options(self.agent._session(session_id))
        )

    async def close_session(self, session_id: str, **kwargs: Any) -> Any:
        await self.agent.close_session(session_id, **kwargs)
        return acp_v2.schema.CloseSessionResponse()

    @staticmethod
    def _config_options(session: ClientSession) -> list[Any]:
        if session.attached:
            return []
        modes = KollabACPAgent._modes(session.engine.approval_mode)
        return [
            acp_v2.schema.SelectSessionConfigOption(
                config_id="mode",
                name="Approval mode",
                category="mode",
                current_value=modes.currentModeId,
                options=[
                    acp_v2.schema.SessionConfigSelectOption(value=mode.id, name=mode.name)
                    for mode in modes.availableModes
                ],
            )
        ]

    async def prompt(self, session_id: str, prompt: list[Any], **kwargs: Any) -> Any:
        if self.connection is None:
            raise RequestError.invalid_params({"reason": "initialize is required"})
        session = self.agent._session(session_id)
        if any(getattr(block, "type", "text") != "text" for block in prompt):
            raise RequestError.invalid_params({"reason": "Kollab ACP prompts currently accept text"})
        text = "".join(str(getattr(block, "text", "")) for block in prompt)
        if not text.strip():
            raise RequestError.invalid_params({"reason": "prompt is empty"})

        # v2 answers a prompt when its message is in the conversation; the idle state ends the turn.
        inserted = asyncio.get_running_loop().create_future()
        message_id = uuid.uuid4().hex
        task = asyncio.create_task(self._turn(session, message_id, prompt, text, inserted))
        session.turns[task] = inserted
        task.add_done_callback(lambda done: session.turns.pop(done, None))
        try:
            await asyncio.wait({inserted})
        except asyncio.CancelledError:
            self._withdraw(task, inserted)
            raise
        if inserted.cancelled():
            raise RequestError(-32800, "Request cancelled")
        inserted.result()
        return acp_v2.schema.PromptResponse(message_id=message_id)

    async def _turn(self, session: ClientSession, message_id: str, prompt: list[Any], text: str,
                    inserted: asyncio.Future) -> None:
        wire = self.connection

        async def accepted() -> None:
            wire.begin_prompt(session.id)
            await wire.connection.session_update(session.id, acp_v2.schema.UserMessageChunk(
                message_id=message_id, content=acp_v2.schema.TextContentBlock(type="text", text=text)))
            await wire.connection.session_update(session.id, acp_v2.schema.RunningSessionStateUpdate())
            if not inserted.done():
                inserted.set_result(None)

        async with session.turn_lock:
            try:
                stop_reason = (await self.agent.prompt(session.id, prompt, accepted=accepted)).stopReason
            except asyncio.CancelledError:
                if inserted.cancelled():
                    raise
                stop_reason = "cancelled"
            except Exception as exc:
                if not inserted.done():
                    inserted.set_exception(exc)
                    return
                logger.warning("ACP turn failed after its prompt was accepted: %s", exc)
                stop_reason = "error"
                # The prompt is already answered, so the reason can only reach the editor as text.
                data = getattr(exc, "data", None)
                reason = data.get("reason") if isinstance(data, dict) else None
                with contextlib.suppress(Exception):
                    await self.agent._text(session.id, str(reason or exc))
            if not inserted.done():  # dropped from the daemon's queue before its turn began
                inserted.cancel()
                return
            with contextlib.suppress(Exception):  # the editor may be gone
                await wire.connection.session_update(
                    session.id, acp_v2.schema.IdleSessionStateUpdate(stop_reason=stop_reason))

    @staticmethod
    def _withdraw(task: asyncio.Task, inserted: asyncio.Future) -> None:
        """Drop a prompt that is not in the conversation yet; one that is keeps running."""
        if inserted.cancel():
            task.cancel()

    async def cancel_session(self, session_id: str, **kwargs: Any) -> None:
        session = self.agent._session(session_id)
        for task, inserted in tuple(session.turns.items()):
            self._withdraw(task, inserted)
        await self.agent.cancel(session_id, **kwargs)


def _create_protocol_router(agent: KollabACPAgent) -> AgentProtocolRouter:
    return AgentProtocolRouter(v2=lambda _connection: _KollabACPAgentV2(agent))


def main(argv: list[str] | None = None, *, protocol: Any = None) -> None:
    parser = argparse.ArgumentParser(prog="kollab acp")
    parser.add_argument("--attach")
    parser.add_argument("--llm")
    args = parser.parse_args(argv)
    if args.attach == "":
        parser.error("--attach requires a non-empty identity")
    protocol = protocol or isolated_stdout()
    agent = KollabACPAgent(attach=args.attach, profile=args.llm)
    router = _create_protocol_router(agent)

    async def run() -> None:
        reader, writer = await acp_streams(protocol)
        first_error = None
        try:
            await router.run(input_stream=writer, output_stream=reader)
        except BaseException as exc:
            first_error = exc
        try:
            await agent.shutdown()
        except BaseException as exc:
            first_error = first_error or exc
        finally:
            writer.close()
        if first_error is not None:
            raise first_error

    try:
        asyncio.run(run())
    except Exception as exc:
        print(f"kollab acp: startup/connection failed ({type(exc).__name__})", file=sys.stderr)
        raise SystemExit(1)
