"""HTTP/SSE bridge to a session daemon's ordered chat stream (#1451)."""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import logging
from typing import Any
from urllib.parse import parse_qs, quote, urlencode, urlsplit

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictStr
from sse_starlette.sse import EventSourceResponse
from starlette.background import BackgroundTask

from kollabor_events.chat_stream import ROLES, ROOM_INPUT, ROW_KINDS, event_problems
from kollabor_rpc import RpcError, RpcHandlerError, RpcMethodNotFound

from .. import media_store
from ..server import get_session_registry
from ..session import EngineSession
from ..session_context import PHONE_STREAM_REVOKED, SESSION_READ_CONTEXT_SCOPE_KEY, SessionReadContext
from .media import _conversations_dir

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/sessions", tags=["chat-stream"])
_TOOL_OUTPUT_CHUNK_CHARS = 32 * 1024
_TOOL_OUTPUT_RPC_BYTES = 256 * 1024
_PART_PAGE_SIZE = 32
_PART_PAGE_RPC_BYTES = 256 * 1024
_DAEMON_CALL_SECONDS = 15.0
_ROW_FIELDS = frozenset(
    {"id", "seq", "kind", "role", "turn_id", "status", "parts", "created_at"}
)


class InputAttachment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: StrictStr = Field(min_length=1, max_length=256)
    content_type: StrictStr = Field(min_length=1, max_length=128)
    data_url: StrictStr = Field(min_length=1)


class InputRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: StrictStr = Field(min_length=1, max_length=256)
    text: StrictStr
    room_peer: StrictStr | None = Field(default=None, min_length=1, max_length=512)
    room_exchange: StrictStr | None = Field(default=None, pattern=r"^exchange-[a-f0-9]{24}$")
    attachments: list[InputAttachment] = Field(default_factory=list, max_length=20)
    goal_reply_id: StrictStr | None = Field(
        default=None, pattern=r"^goal-[0-9a-f]{32}$"
    )


class RoomStop(BaseModel):
    model_config = ConfigDict(extra="forbid")

    room_id: StrictStr = Field(pattern=r"^room-[a-f0-9]{24}$")
    exchange: StrictStr = Field(pattern=r"^exchange-[a-f0-9]{24}$")


class RoomMembership(BaseModel):
    model_config = ConfigDict(extra="forbid")

    room_id: StrictStr = Field(pattern=r"^room-[a-f0-9]{24}$")
    peer: StrictStr = Field(min_length=1, max_length=512)
    name: StrictStr | None = Field(min_length=1, max_length=80)


class GoalReplyPollRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    goal_reply_id: StrictStr = Field(pattern=r"^goal-[0-9a-f]{32}$")


AGENT_NEEDS_RESTART = "This agent runs an older version of Kollab. Restart it to chat here."


def _get_session(session_id: str) -> Any:
    session = get_session_registry().get(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")
    return session


def _get_rpc(session_id: str) -> tuple[Any, Any]:
    session = _get_session(session_id)
    daemon = getattr(session, "daemon", None)
    rpc = getattr(daemon, "rpc", None) if daemon is not None else None
    if not callable(getattr(rpc, "call", None)):
        raise HTTPException(
            status_code=503, detail="The session daemon is unavailable."
        )
    return session, rpc


async def _call_daemon(session_id: str, method: str, params: dict[str, Any]) -> Any:
    session, rpc = _get_rpc(session_id)
    # An agent on another device answers over the relay: its handle carries a
    # longer state budget (#880).
    budget = getattr(session.daemon, "state_timeout", None) or _DAEMON_CALL_SECONDS
    try:
        return await rpc.call(method, params, timeout=budget)
    except RpcMethodNotFound:
        # The daemon predates the chat stream: it keeps running its start-time code until restarted.
        raise HTTPException(status_code=426, detail=AGENT_NEEDS_RESTART) from None
    except RpcHandlerError as exc:
        logger.debug("chat stream daemon action %s failed: %s", method, exc)
        raise HTTPException(
            status_code=502,
            detail="The local daemon could not complete the chat action.",
        ) from None
    except RpcError:
        raise HTTPException(
            status_code=503, detail="The session daemon is unavailable."
        ) from None


def _person_acted(session_id: str, input_id: str) -> None:
    """A person sent this message, sent it now, or took it back."""
    if EngineSession.phone_notifier is not None:
        EngineSession.phone_notifier.person_acted(session_id, input_id)


def _event_payload(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    event = value.get("event") if value.get("type") == "chat_stream" else None
    if not isinstance(event, dict):
        return None
    if (
        not isinstance(event.get("seq"), int)
        or isinstance(event.get("seq"), bool)
        or not isinstance(event.get("conversation_uid"), str)
        or not isinstance(event.get("generation"), str)
        or not event["generation"]
        or not isinstance(event.get("type"), str)
        or not isinstance(event.get("data"), dict)
    ):
        return None
    return event


def _sse_event(event: dict[str, Any]) -> dict[str, str]:
    # The data line is the whole protocol event, including its contract type.
    return {"data": json.dumps(event, ensure_ascii=False, separators=(",", ":"))}


def _cursor_after(event: dict[str, Any]) -> int:
    data = event.get("data")
    if event.get("type") == "snapshot" and isinstance(data, dict):
        next_seq = data.get("next_seq")
        if (
            isinstance(next_seq, int)
            and not isinstance(next_seq, bool)
            and next_seq >= 0
        ):
            return next_seq - 1
    seq = event.get("seq")
    return seq if isinstance(seq, int) and not isinstance(seq, bool) else -1


async def _read_events(
    session_id: str,
    session: Any,
    *,
    after: int | None,
    conversation_uid: str | None,
    generation: str | None,
) -> list[dict[str, Any]]:
    result = await _call_daemon(
        session_id,
        "state.chat_stream.subscribe",
        {
            "after": after,
            "conversation_uid": conversation_uid,
            "generation": generation,
        },
    )
    events = result.get("events") if isinstance(result, dict) else None
    if not isinstance(events, list) or any(
        not isinstance(event, dict)
        or not isinstance(event.get("generation"), str)
        or not event["generation"]
        for event in events
    ):
        raise HTTPException(
            status_code=502, detail="The local daemon returned an invalid chat stream."
        )
    for event in events:
        _materialize_event_images(event, session_id)
        await _materialize_event_media(event, session, session_id)
    return events


async def _materialize_history_media(
    rows: Any, session: Any, session_id: str
) -> None:
    """Add locally stored image slots to rows by their daemon input id."""
    if not isinstance(rows, list):
        return
    user_rows = [
        row for row in rows
        if isinstance(row, dict) and row.get("role") == "user"
    ]
    if not user_rows:
        return

    get_history = getattr(session, "get_history_nonblocking", None)
    if not callable(get_history):
        return
    snapshot = await get_history()
    history = snapshot.get("history") if isinstance(snapshot, dict) else None
    if not isinstance(history, list):
        return

    history_rows = [dict(row) for row in history if isinstance(row, dict)]
    history_image_count = sum(
        media_store.count_image_tokens(row.get("content"))
        for row in history_rows
        if row.get("role") == "user"
    )
    conversations_dir = _conversations_dir()
    skip = max(
        0,
        media_store.slot_count(conversations_dir, session_id) - history_image_count,
    )
    media_store.attach_media_to_rows(
        conversations_dir, session_id, history_rows, skip=skip
    )

    slots_by_request: dict[str, list[dict[str, Any]]] = {}
    for row in history_rows:
        if row.get("role") != "user" or not isinstance(row.get("media"), list):
            continue
        metadata = row.get("metadata")
        stream_inputs = (
            metadata.get("chat_stream_inputs") if isinstance(metadata, dict) else None
        )
        if isinstance(stream_inputs, list) and stream_inputs:
            slots_by_input: dict[str, list[dict[str, Any]]] = {}
            offset = 0
            valid_inputs = True
            for stream_input in stream_inputs:
                if (
                    not isinstance(stream_input, dict)
                    or not isinstance(stream_input.get("request_id"), str)
                    or not stream_input["request_id"]
                    or "content" not in stream_input
                ):
                    valid_inputs = False
                    break
                count = media_store.count_image_tokens(stream_input["content"])
                if count:
                    slots_by_input.setdefault(stream_input["request_id"], []).extend(
                        row["media"][offset : offset + count]
                    )
                offset += count
            if valid_inputs and offset == len(row["media"]):
                slots_by_request.update(slots_by_input)
            # Input-local token counts are needed to split a batched history
            # row safely. Do not assign its combined slots to only the first id
            # when the persisted input metadata is incomplete or inconsistent.
            continue
        request_id = metadata.get("request_id") if isinstance(metadata, dict) else None
        if not isinstance(request_id, str) or not request_id:
            handoff = metadata.get("queue_handoff") if isinstance(metadata, dict) else None
            request_id = handoff.get("request_id") if isinstance(handoff, dict) else None
        if isinstance(request_id, str) and request_id:
            slots_by_request[request_id] = row["media"]

    for row in user_rows:
        slots = slots_by_request.get(row.get("id"))
        if slots is not None:
            row["media"] = slots


async def _materialize_event_media(
    event: dict[str, Any], session: Any, session_id: str
) -> None:
    data = event.get("data")
    if not isinstance(data, dict):
        return
    if event.get("type") in {"snapshot", "replace"}:
        await _materialize_history_media(data.get("rows"), session, session_id)
    elif event.get("type") == "row.upsert":
        await _materialize_history_media([data], session, session_id)


def _valid_row(value: Any) -> bool:
    if (
        not isinstance(value, dict)
        or set(value) - {"chat_stream_parts_preview"} != _ROW_FIELDS
    ):
        return False
    seq = value.get("seq")
    kind = value.get("kind")
    role = value.get("role")
    valid = (
        isinstance(value.get("id"), str)
        and bool(value["id"])
        and isinstance(seq, int)
        and not isinstance(seq, bool)
        and seq >= 0
        and isinstance(kind, str)
        and kind in ROW_KINDS
        and isinstance(role, str)
        and role in ROLES
        and (value.get("turn_id") is None or isinstance(value["turn_id"], str))
        and isinstance(value.get("status"), str)
        and isinstance(value.get("parts"), list)
        and all(isinstance(part, dict) for part in value["parts"])
        and isinstance(value.get("created_at"), str)
    )
    marker = value.get("chat_stream_parts_preview")
    if marker is not None:
        valid = valid and (
            isinstance(marker, dict)
            and marker.get("kind") == "chat-stream-parts-preview"
            and marker.get("row_id") == value.get("id")
            and isinstance(marker.get("part_count"), int)
            and not isinstance(marker.get("part_count"), bool)
            and marker["part_count"] >= 0
            and isinstance(marker.get("output_bytes"), int)
            and not isinstance(marker.get("output_bytes"), bool)
            and marker["output_bytes"] >= 0
            and isinstance(marker.get("output_chars"), int)
            and not isinstance(marker.get("output_chars"), bool)
            and marker["output_chars"] >= 0
            and isinstance(marker.get("output_revision"), str)
            and len(marker["output_revision"]) == 64
            and all(character in "0123456789abcdef" for character in marker["output_revision"])
            and marker.get("output_type") == "json"
        )
    return valid


def _resolved_image_url(url: Any, session_id: str) -> str | None:
    if not isinstance(url, str) or not url.startswith("kollab-queue-image:"):
        return url if isinstance(url, str) else None
    try:
        query = parse_qs(
            urlsplit(url).query,
            keep_blank_values=True,
            strict_parsing=True,
        )
    except ValueError:
        return None
    fields = ("conversation_uid", "request_id", "ref")
    values = [query.get(field) for field in fields]
    if any(
        not isinstance(value, list) or len(value) != 1 or not value[0]
        for value in values
    ):
        return None
    conversation_uid, request_id, ref = (value[0] for value in values)
    path = (
        f"/sessions/{quote(session_id, safe='')}/web-message-queue/items/"
        f"{quote(request_id, safe='')}/attachments/{quote(ref, safe='')}"
    )
    return f"{path}?{urlencode({'conversation_uid': conversation_uid})}"


def _materialize_row_images(rows: Any, session_id: str) -> None:
    if not isinstance(rows, list):
        return
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("parts"), list):
            continue
        parts_marker = row.get("chat_stream_parts_preview")
        if isinstance(parts_marker, dict):
            row["chat_stream_parts_preview"] = {
                **parts_marker,
                "session_id": session_id,
            }
        parts = []
        for part in row["parts"]:
            if not isinstance(part, dict):
                parts.append(part)
                continue

            materialized = dict(part)
            for field, kind in (
                ("chat_stream_result_preview", "chat-stream-tool-output-preview"),
                ("chat_stream_args_preview", "chat-stream-content-preview"),
                ("chat_stream_content_preview", "chat-stream-content-preview"),
                ("chat_stream_part_preview", "chat-stream-part-preview"),
            ):
                marker = part.get(field)
                if isinstance(marker, dict) and marker.get("kind") == kind:
                    materialized[field] = {**marker, "session_id": session_id}

            if part.get("type") != "image":
                parts.append(materialized)
                continue

            resolved = _resolved_image_url(materialized.get("url"), session_id)
            if resolved is not None:
                materialized["url"] = resolved
                parts.append(materialized)
            else:
                parts.append(
                    {"type": "text", "text": "[Image attachment unavailable.]"}
                )
        row["parts"] = parts


def _chat_parts_page_size(payload: dict[str, Any]) -> int:
    return len(
        json.dumps(payload, ensure_ascii=True, separators=(",", ":")).encode(
            "utf-8"
        )
    )


def _oversized_chat_part_placeholder(
    part: Any,
    *,
    original_part: Any,
    row_id: str,
    part_index: int,
    session_id: str,
) -> dict[str, Any]:
    if isinstance(part, dict):
        marker = part.get("chat_stream_part_preview")
        if not isinstance(marker, dict):
            try:
                content = json.dumps(
                    original_part,
                    ensure_ascii=False,
                    allow_nan=False,
                    default=str,
                    separators=(",", ":"),
                )
            except (OverflowError, TypeError, ValueError):
                content = json.dumps(
                    str(original_part),
                    ensure_ascii=False,
                    allow_nan=False,
                    separators=(",", ":"),
                )
            marker = {
                "kind": "chat-stream-part-preview",
                "row_id": row_id,
                "part_index": part_index,
                "output_bytes": len(content.encode("utf-8", errors="replace")),
                "output_chars": len(content),
                "output_type": "json",
                "output_revision": hashlib.sha256(
                    b"json\0" + content.encode("utf-8", errors="replace")
                ).hexdigest(),
                "preview": content[:1024],
                "session_id": session_id,
            }
        bounded_marker = {
            key: value
            for key, value in marker.items()
            if key
            in {
                "kind",
                "row_id",
                "part_index",
                "output_bytes",
                "output_chars",
                "output_type",
                "output_revision",
                "preview",
                "session_id",
            }
        }
        preview = bounded_marker.get("preview")
        if isinstance(preview, str):
            bounded_marker["preview"] = preview[:1024]
        return {
            "type": "text",
            "text": "[Large part. Expand to load full content.]",
            "chat_stream_part_preview": bounded_marker,
        }
    raise HTTPException(
        status_code=502,
        detail="The local daemon returned an invalid oversized chat parts item.",
    )


def _materialize_event_images(event: dict[str, Any], session_id: str) -> None:
    data = event.get("data")
    if not isinstance(data, dict):
        return
    if event.get("type") in {"snapshot", "replace"}:
        _materialize_row_images(data.get("rows"), session_id)
    elif event.get("type") == "row.upsert":
        _materialize_row_images([data], session_id)


@router.get("/{session_id}/rows")
async def older_rows(
    session_id: str,
    before: str | None = Query(default=None, max_length=8192),
    limit: int = Query(default=50, ge=1, le=100),
):
    """Return an older page in the daemon's chat stream row shape."""
    session = _get_session(session_id)
    result = await _call_daemon(
        session_id,
        "state.chat_stream.rows",
        {"before": before, "limit": limit},
    )
    if isinstance(result, dict):
        error = result.get("error")
        if isinstance(error, str) and error in {
            "stale_cursor",
            "conversation_changed",
        }:
            raise HTTPException(
                status_code=409,
                detail="The conversation changed. Reload recent rows and try again.",
            )
        if error == "invalid_cursor":
            raise HTTPException(status_code=400, detail="Invalid row cursor.")
        if error == "invalid_request":
            raise HTTPException(status_code=400, detail="Invalid row request.")

    rows = result.get("rows") if isinstance(result, dict) else None
    older = result.get("older") if isinstance(result, dict) else None
    if (
        not isinstance(rows, list)
        or any(not _valid_row(row) for row in rows)
        or (
            older is not None
            and (not isinstance(older, str) or not older or len(older) > 8192)
        )
    ):
        raise HTTPException(
            status_code=502, detail="The local daemon returned invalid chat rows."
        )
    _materialize_row_images(rows, session_id)
    await _materialize_history_media(rows, session, session_id)
    return {"rows": rows, "older": older}


@router.get("/{session_id}/chat-stream/rows/{row_id}/tool-output")
async def chat_stream_tool_output(
    session_id: str,
    row_id: str,
    tool_call_id: str = Query(min_length=1, max_length=512),
    output_revision: str = Query(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$"),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=_TOOL_OUTPUT_CHUNK_CHARS, ge=1, le=_TOOL_OUTPUT_CHUNK_CHARS),
):
    """Return a bounded chunk of one tool result for an authenticated session."""
    result = await _call_daemon(
        session_id,
        "state.chat_stream.tool_output",
        {
            "row_id": row_id,
            "tool_call_id": tool_call_id,
            "output_revision": output_revision,
            "offset": offset,
            "limit": limit,
        },
    )
    if isinstance(result, dict):
        error = result.get("error")
        if error == "not_found":
            raise HTTPException(status_code=404, detail="Tool output not found.")
        if error == "invalid_request":
            raise HTTPException(status_code=400, detail="Invalid tool output request.")
        if error == "output_changed":
            raise HTTPException(
                status_code=409,
                detail="The tool output changed. Reload the current chat row.",
            )
    content = result.get("content") if isinstance(result, dict) else None
    next_offset = result.get("next_offset") if isinstance(result, dict) else None
    total_chars = result.get("total_chars") if isinstance(result, dict) else None
    output_type = result.get("output_type") if isinstance(result, dict) else None
    returned_revision = result.get("output_revision") if isinstance(result, dict) else None
    done = result.get("done") if isinstance(result, dict) else None
    if (
        not isinstance(result, dict)
        or result.get("row_id") != row_id
        or result.get("tool_call_id") != tool_call_id
        or result.get("offset") != offset
        or not isinstance(content, str)
        or len(content) > limit
        or isinstance(next_offset, bool)
        or not isinstance(next_offset, int)
        or isinstance(total_chars, bool)
        or not isinstance(total_chars, int)
        or total_chars < 0
        or output_type not in {"text", "json"}
        or returned_revision != output_revision
        or not isinstance(done, bool)
        or next_offset != offset + len(content)
        or next_offset > total_chars
        or done != (next_offset >= total_chars)
    ):
        raise HTTPException(
            status_code=502,
            detail="The local daemon returned an invalid tool output chunk.",
        )
    payload = {
        "row_id": row_id,
        "tool_call_id": tool_call_id,
        "offset": offset,
        "next_offset": next_offset,
        "total_chars": total_chars,
        "output_type": output_type,
        "output_revision": output_revision,
        "content": content,
        "done": done,
    }
    if len(json.dumps(payload, ensure_ascii=True, separators=(",", ":")).encode("utf-8")) > _TOOL_OUTPUT_RPC_BYTES:
        raise HTTPException(
            status_code=502,
            detail="The local daemon returned an oversized tool output chunk.",
        )
    return payload


@router.get("/{session_id}/chat-stream/rows/{row_id}/content")
async def chat_stream_content(
    session_id: str,
    row_id: str,
    part_index: int = Query(ge=0),
    field: str = Query(pattern=r"^(text|reasoning|args|part)$"),
    output_revision: str = Query(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$"),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=_TOOL_OUTPUT_CHUNK_CHARS, ge=1, le=_TOOL_OUTPUT_CHUNK_CHARS),
):
    """Return a bounded chunk of one authenticated chat row content field."""
    result = await _call_daemon(
        session_id,
        "state.chat_stream.content",
        {
            "row_id": row_id,
            "part_index": part_index,
            "field": field,
            "output_revision": output_revision,
            "offset": offset,
            "limit": limit,
        },
    )
    if isinstance(result, dict):
        error = result.get("error")
        if error == "not_found":
            raise HTTPException(status_code=404, detail="Chat content not found.")
        if error == "invalid_request":
            raise HTTPException(status_code=400, detail="Invalid chat content request.")
        if error == "output_changed":
            raise HTTPException(
                status_code=409,
                detail="The chat content changed. Reload the current chat row.",
            )
    content = result.get("content") if isinstance(result, dict) else None
    next_offset = result.get("next_offset") if isinstance(result, dict) else None
    total_chars = result.get("total_chars") if isinstance(result, dict) else None
    output_type = result.get("output_type") if isinstance(result, dict) else None
    returned_revision = result.get("output_revision") if isinstance(result, dict) else None
    done = result.get("done") if isinstance(result, dict) else None
    if (
        not isinstance(result, dict)
        or result.get("row_id") != row_id
        or result.get("part_index") != part_index
        or result.get("field") != field
        or result.get("offset") != offset
        or not isinstance(content, str)
        or len(content) > limit
        or isinstance(next_offset, bool)
        or not isinstance(next_offset, int)
        or isinstance(total_chars, bool)
        or not isinstance(total_chars, int)
        or total_chars < 0
        or output_type not in {"text", "json"}
        or returned_revision != output_revision
        or not isinstance(done, bool)
        or next_offset != offset + len(content)
        or next_offset > total_chars
        or done != (next_offset >= total_chars)
    ):
        raise HTTPException(
            status_code=502,
            detail="The local daemon returned an invalid chat content chunk.",
        )
    payload = {
        "row_id": row_id,
        "part_index": part_index,
        "field": field,
        "offset": offset,
        "next_offset": next_offset,
        "total_chars": total_chars,
        "output_type": output_type,
        "output_revision": output_revision,
        "content": content,
        "done": done,
    }
    if len(json.dumps(payload, ensure_ascii=True, separators=(",", ":")).encode("utf-8")) > _TOOL_OUTPUT_RPC_BYTES:
        raise HTTPException(
            status_code=502,
            detail="The local daemon returned an oversized chat content chunk.",
        )
    return payload


@router.get("/{session_id}/chat-stream/rows/{row_id}/parts")
async def chat_stream_parts(
    session_id: str,
    row_id: str,
    output_revision: str = Query(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$"),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=_PART_PAGE_SIZE, ge=1, le=_PART_PAGE_SIZE),
):
    """Return a bounded page of parts for a large authenticated chat row."""
    result = await _call_daemon(
        session_id,
        "state.chat_stream.parts",
        {
            "row_id": row_id,
            "output_revision": output_revision,
            "offset": offset,
            "limit": limit,
        },
    )
    if isinstance(result, dict):
        error = result.get("error")
        if error == "not_found":
            raise HTTPException(status_code=404, detail="Chat row parts not found.")
        if error == "invalid_request":
            raise HTTPException(status_code=400, detail="Invalid chat parts request.")
        if error == "output_changed":
            raise HTTPException(
                status_code=409,
                detail="The chat row changed. Reload the current chat row.",
            )
    parts = result.get("parts") if isinstance(result, dict) else None
    next_offset = result.get("next_offset") if isinstance(result, dict) else None
    total_parts = result.get("total_parts") if isinstance(result, dict) else None
    done = result.get("done") if isinstance(result, dict) else None
    if (
        not isinstance(result, dict)
        or result.get("row_id") != row_id
        or result.get("offset") != offset
        or isinstance(next_offset, bool)
        or not isinstance(next_offset, int)
        or not offset <= next_offset <= offset + limit
        or isinstance(total_parts, bool)
        or not isinstance(total_parts, int)
        or total_parts < 0
        or next_offset > total_parts
        or not isinstance(parts, list)
        or len(parts) != next_offset - offset
        or any(not isinstance(part, dict) for part in parts)
        or not isinstance(done, bool)
        or done != (next_offset >= total_parts)
        or result.get("output_revision") != output_revision
    ):
        raise HTTPException(
            status_code=502,
            detail="The local daemon returned an invalid chat parts page.",
        )
    probe_row = {
        "id": row_id,
        "seq": 0,
        "kind": "reply",
        "role": "assistant",
        "turn_id": None,
        "status": "completed",
        "parts": parts,
        "created_at": "",
    }
    if event_problems({
        "seq": 0,
        "conversation_uid": "parts-page-validation",
        "generation": "parts-page-validation",
        "type": "row.upsert",
        "data": probe_row,
    }):
        raise HTTPException(
            status_code=502,
            detail="The local daemon returned invalid chat parts.",
        )
    for part_index, part in enumerate(parts, start=offset):
        marker = part.get("chat_stream_part_preview")
        if marker is None:
            continue
        if (
            not isinstance(marker, dict)
            or marker.get("kind") != "chat-stream-part-preview"
            or marker.get("row_id") != row_id
            or marker.get("part_index") != part_index
            or isinstance(marker.get("part_index"), bool)
            or not isinstance(marker.get("output_bytes"), int)
            or isinstance(marker.get("output_bytes"), bool)
            or marker["output_bytes"] < 0
            or not isinstance(marker.get("output_chars"), int)
            or isinstance(marker.get("output_chars"), bool)
            or marker["output_chars"] < 0
            or marker.get("output_type") != "json"
            or not isinstance(marker.get("output_revision"), str)
            or len(marker["output_revision"]) != 64
            or any(character not in "0123456789abcdef" for character in marker["output_revision"])
            or not isinstance(marker.get("preview"), str)
        ):
            raise HTTPException(
                status_code=502,
                detail="The local daemon returned invalid chat part metadata.",
            )
    payload = {
        "row_id": row_id,
        "offset": offset,
        "next_offset": next_offset,
        "total_parts": total_parts,
        "output_revision": output_revision,
        "parts": parts,
        "done": done,
    }
    if _chat_parts_page_size(payload) > _PART_PAGE_RPC_BYTES:
        raise HTTPException(
            status_code=502,
            detail="The local daemon returned an oversized chat parts page.",
        )
    materialized_parts = {"parts": copy.deepcopy(parts)}
    _materialize_row_images([materialized_parts], session_id)
    payload["parts"] = materialized_parts["parts"]
    part_sizes = [
        len(json.dumps(part, ensure_ascii=True, separators=(",", ":")).encode("utf-8"))
        for part in payload["parts"]
    ]
    part_bytes = sum(part_sizes) + max(0, len(part_sizes) - 1)

    def page_size() -> int:
        envelope = dict(payload)
        envelope["parts"] = []
        return (
            len(
                json.dumps(
                    envelope, ensure_ascii=True, separators=(",", ":")
                ).encode("utf-8")
            )
            + part_bytes
        )

    while (
        page_size() > _PART_PAGE_RPC_BYTES
        and len(payload["parts"]) > 1
    ):
        payload["parts"].pop()
        removed_size = part_sizes.pop()
        part_bytes -= removed_size
        if part_sizes:
            part_bytes -= 1
        payload["next_offset"] = offset + len(payload["parts"])
        payload["done"] = payload["next_offset"] >= total_parts
    if page_size() > _PART_PAGE_RPC_BYTES and payload["parts"]:
        payload["parts"][0] = _oversized_chat_part_placeholder(
            payload["parts"][0],
            original_part=parts[0],
            row_id=row_id,
            part_index=offset,
            session_id=session_id,
        )
        part_sizes[0] = len(
            json.dumps(payload["parts"][0], ensure_ascii=True, separators=(",", ":")).encode("utf-8")
        )
        part_bytes = part_sizes[0]
        if len(part_sizes) > 1:
            part_bytes += sum(part_sizes[1:]) + len(part_sizes) - 1
        payload["next_offset"] = offset + 1
        payload["done"] = payload["next_offset"] >= total_parts
        if page_size() > _PART_PAGE_RPC_BYTES:
            marker = payload["parts"][0].get("chat_stream_part_preview")
            if isinstance(marker, dict):
                marker["preview"] = ""
                part_sizes[0] = len(
                    json.dumps(
                        payload["parts"][0],
                        ensure_ascii=True,
                        separators=(",", ":"),
                    ).encode("utf-8")
                )
                part_bytes = part_sizes[0] + sum(part_sizes[1:]) + max(
                    0, len(part_sizes) - 1
                )
    if page_size() > _PART_PAGE_RPC_BYTES:
        raise HTTPException(
            status_code=502,
            detail="The local daemon returned an oversized chat parts item.",
        )
    return payload


@router.get("/{session_id}/stream")
async def chat_stream(
    session_id: str,
    request: Request,
    after: int | None = Query(default=None, ge=0),
    conversation_uid: str | None = Query(default=None, min_length=1, max_length=256),
    generation: str | None = Query(default=None, min_length=1, max_length=128),
):
    """Relay initial replay and live daemon events as SSE data lines."""
    session, _rpc = _get_rpc(session_id)
    scope_state = request.scope.get("state", {})
    context = scope_state.get(SESSION_READ_CONTEXT_SCOPE_KEY) if isinstance(scope_state, dict) else None
    if not isinstance(context, SessionReadContext):
        context = None
    try:
        queue = session.subscribe(context=context) if context else session.subscribe()
    except AttributeError, RuntimeError:
        raise HTTPException(
            status_code=503, detail="The session event stream is unavailable."
        ) from None
    initial_drops = getattr(queue, "dropped_count", 0)

    # `after` alone, or a cursor without all identity fields, cannot be
    # replayed safely. Treat it as a fresh connection for older callers.
    cursor_is_complete = (
        after is not None and conversation_uid is not None and generation is not None
    )
    requested_after = after if cursor_is_complete else None

    try:
        initial = await _read_events(
            session_id,
            session,
            after=requested_after,
            conversation_uid=conversation_uid,
            generation=generation,
        )
    except BaseException:
        session.unsubscribe(queue)
        raise

    async def event_generator():
        last_seq = -1
        last_uid = conversation_uid
        last_generation = generation
        received_initial_cursor = False
        drops_seen = initial_drops
        pending_frame = None
        try:
            for event in initial:
                if context and context.revoked:
                    return
                seq = event.get("seq")
                uid = event.get("conversation_uid")
                event_generation = event.get("generation")
                if (
                    not isinstance(seq, int)
                    or isinstance(seq, bool)
                    or not isinstance(uid, str)
                    or not isinstance(event_generation, str)
                    or not event_generation
                ):
                    continue
                if seq <= last_seq:
                    continue
                last_seq, last_uid, last_generation = (
                    _cursor_after(event),
                    uid,
                    event_generation,
                )
                received_initial_cursor = True
                if context and context.revoked:
                    return
                yield _sse_event(event)
            if not received_initial_cursor and cursor_is_complete:
                last_seq = requested_after if requested_after is not None else -1

            while not await request.is_disconnected():
                if context and context.revoked:
                    return
                if getattr(queue, "dropped_count", 0) != drops_seen:
                    drops_seen = getattr(queue, "dropped_count", 0)
                    replay = await _read_events(
                        session_id, session, after=last_seq if last_seq >= 0 else None,
                        conversation_uid=last_uid, generation=last_generation,
                    )
                    for missed in replay:
                        if context and context.revoked:
                            return
                        missed_seq = missed.get("seq")
                        missed_uid = missed.get("conversation_uid")
                        missed_generation = missed.get("generation")
                        if (not isinstance(missed_seq, int) or isinstance(missed_seq, bool)
                                or not isinstance(missed_uid, str) or not isinstance(missed_generation, str)):
                            continue
                        if missed.get("type") != "snapshot" and (
                            missed_uid != last_uid or missed_generation != last_generation or missed_seq <= last_seq
                        ):
                            continue
                        last_seq, last_uid, last_generation = _cursor_after(missed), missed_uid, missed_generation
                        if context and context.revoked:
                            return
                        yield _sse_event(missed)
                try:
                    if pending_frame is not None:
                        frame, pending_frame = pending_frame, None
                    else:
                        frame = await asyncio.wait_for(queue.get(), timeout=15.0)
                except asyncio.TimeoutError:
                    yield {"comment": "keepalive"}
                    continue
                if frame is PHONE_STREAM_REVOKED or (context and context.revoked):
                    return
                if getattr(queue, "dropped_count", 0) != drops_seen:
                    pending_frame = frame
                    continue
                if (frame is None or (isinstance(frame, dict) and frame.get("type") == "daemon_closed")
                        or getattr(frame, "name", None) == "daemon_closed"):
                    return

                event = _event_payload(frame)
                if event is None:
                    continue
                if event.get("type") in {"snapshot", "replace", "row.upsert"}:
                    event = copy.copy(event)
                    event["data"] = copy.copy(event["data"])
                    if event.get("type") in {"snapshot", "replace"}:
                        rows = event["data"].get("rows")
                        if isinstance(rows, list):
                            event["data"]["rows"] = [
                                copy.copy(row) if isinstance(row, dict) else row
                                for row in rows
                            ]
                    _materialize_event_images(event, session_id)
                    await _materialize_event_media(event, session, session_id)
                seq = event["seq"]
                event_uid = event["conversation_uid"]
                event_generation = event["generation"]
                if event_uid != last_uid or event_generation != last_generation:
                    snapshot = await _read_events(
                        session_id,
                        session,
                        after=None,
                        conversation_uid=event_uid,
                        generation=event_generation,
                    )
                    refreshed = False
                    for current in snapshot:
                        current_uid = current.get("conversation_uid")
                        current_generation = current.get("generation")
                        current_seq = current.get("seq")
                        if (
                            current.get("type") != "snapshot"
                            or not isinstance(current_uid, str)
                            or not isinstance(current_seq, int)
                            or isinstance(current_seq, bool)
                            or not isinstance(current_generation, str)
                            or not current_generation
                        ):
                            continue
                        last_seq, last_uid, last_generation = (
                            _cursor_after(current),
                            current_uid,
                            current_generation,
                        )
                        if context and context.revoked:
                            return
                        yield _sse_event(current)
                        refreshed = True
                        break
                    if (
                        not refreshed
                        or event_uid != last_uid
                        or event_generation != last_generation
                    ):
                        continue
                if seq <= last_seq:
                    continue
                if last_seq >= 0 and seq > last_seq + 1:
                    replay = await _read_events(
                        session_id,
                        session,
                        after=last_seq,
                        conversation_uid=last_uid,
                        generation=last_generation,
                    )
                    for missed in replay:
                        missed_seq = missed.get("seq")
                        missed_uid = missed.get("conversation_uid")
                        missed_generation = missed.get("generation")
                        if missed.get("type") == "snapshot":
                            if (
                                not isinstance(missed_uid, str)
                                or not isinstance(missed_generation, str)
                                or not missed_generation
                            ):
                                continue
                            last_seq, last_uid, last_generation = (
                                _cursor_after(missed),
                                missed_uid,
                                missed_generation,
                            )
                            if context and context.revoked:
                                return
                            yield _sse_event(missed)
                            continue
                        if (
                            not isinstance(missed_seq, int)
                            or isinstance(missed_seq, bool)
                            or not isinstance(missed_uid, str)
                            or missed_uid != last_uid
                            or missed_generation != last_generation
                            or missed_seq <= last_seq
                        ):
                            continue
                        last_seq, last_uid = missed_seq, missed_uid
                        if context and context.revoked:
                            return
                        yield _sse_event(missed)
                    if (
                        seq <= last_seq
                        or event_uid != last_uid
                        or event_generation != last_generation
                    ):
                        continue
                last_seq, last_uid, last_generation = (
                    _cursor_after(event),
                    event["conversation_uid"],
                    event_generation,
                )
                if context and context.revoked:
                    return
                yield _sse_event(event)
        except HTTPException:
            return
        finally:
            session.unsubscribe(queue)

    return EventSourceResponse(
        event_generator(), background=BackgroundTask(session.unsubscribe, queue)
    )


@router.post("/{session_id}/room-stop")
async def room_stop(session_id: str, body: RoomStop):
    result = await _call_daemon(session_id, "state.chat_stream.room_stop", body.model_dump())
    if not isinstance(result, dict) or "stopped" not in result:
        raise HTTPException(409, "Room membership changed.")
    return result


@router.post("/{session_id}/room-membership")
async def room_membership(session_id: str, body: RoomMembership):
    """Membership is a scoped HUD update, never a synthetic user turn."""
    target, target_rpc = _get_rpc(session_id)
    partner = None
    if body.name is not None:
        peer, peer_rpc = _get_rpc(body.peer)
        if peer is target or peer.daemon is target.daemon or peer_rpc is target_rpc:
            raise HTTPException(409, "Choose two different running agents.")
        partner = getattr(peer.daemon, "identity", None) or body.peer
    result = await _call_daemon(session_id, "state.chat_stream.room_membership", {
        "room_id": body.room_id, "member": session_id, "peer": body.peer,
        "partner": partner[:128] if isinstance(partner, str) else None, "name": body.name,
    })
    if not isinstance(result, dict) or result.get("joined") is not (body.name is not None):
        raise HTTPException(409, "Room membership changed. Check both agents.")
    return result


async def _room_params(session_id: str, body: InputRequest) -> dict[str, Any]:
    """Resolve only an attached peer. Never accept peer output from the client."""
    peer_id = body.room_peer
    if (
        not peer_id or peer_id == session_id or not body.room_exchange or not ROOM_INPUT.fullmatch(body.id)
        or (body.attachments and "-reply-" in body.id) or body.goal_reply_id or body.text.lstrip().startswith("/")
    ):
        raise HTTPException(422, "Rooms accept messages and images from you for two distinct agents.")
    target, target_rpc = _get_rpc(session_id)
    peer, peer_rpc = _get_rpc(peer_id)
    if peer is target or peer.daemon is target.daemon or peer_rpc is target_rpc:
        raise HTTPException(409, "Choose two different running agents.")
    reply = await _call_daemon(
        peer_id,
        "state.chat_stream.room_reply",
        {"id": body.id, "member": peer_id, "peer": session_id, "exchange": body.room_exchange},
    )
    # EngineSession can be retained across a daemon restart. Recheck both
    # endpoints after awaiting the peer, before any reply leaves the engine.
    if (
        _get_session(session_id) is not target
        or _get_session(peer_id) is not peer
        or _get_rpc(session_id)[1] is not target_rpc
        or _get_rpc(peer_id)[1] is not peer_rpc
        or not isinstance(reply, dict)
        or "reply" not in reply
    ):
        raise HTTPException(409, "Room membership changed. Create a new room.")
    # The recipient already knows its partner from authenticated membership.
    return {"member": session_id, "peer": peer_id, "reply": reply["reply"], "exchange": body.room_exchange}


@router.post("/{session_id}/inputs", status_code=202)
async def add_input(session_id: str, body: InputRequest):
    if body.id.startswith("room-post-"):
        raise HTTPException(422, "Reserved room post ID.")
    room = None
    if body.room_peer is not None or body.room_exchange is not None or body.id.startswith("web-room-"):
        room = await _room_params(session_id, body)
    if "-reply-" not in body.id:  # the page passes an agent's reply on by itself
        _person_acted(session_id, body.id)
    try:
        result = await _call_daemon(
            session_id,
            "state.chat_stream.add_room_input" if room else "state.chat_stream.add_input",
            {
                "id": body.id,
                "text": body.text,
                **({"room": room} if room else {}),
                "attachments": [
                    attachment.model_dump() for attachment in body.attachments
                ],
                **(
                    {"goal_reply_id": body.goal_reply_id}
                    if body.goal_reply_id is not None
                    else {}
                ),
            },
        )
    except HTTPException as exc:
        if (
            exc.status_code != 426
            or room is not None
            or body.attachments
            or body.goal_reply_id is not None
        ):
            raise
        session = _get_session(session_id)
        accepted = await session.send_message(body.text, request_id=body.id)
        if not isinstance(accepted, dict) or not accepted.get("accepted"):
            reason = (
                accepted.get("reason", "rejected")
                if isinstance(accepted, dict)
                else "rejected"
            )
            status = 409 if "in flight" in reason else 400
            detail = (
                accepted.get("message") or reason
                if isinstance(accepted, dict)
                else reason
            )
            raise HTTPException(status_code=status, detail=detail)
        return {"id": body.id, "state": "started"}
    if isinstance(result, dict) and result.get("error") == (
        "input id is already bound to different content"
    ):
        raise HTTPException(
            status_code=409,
            detail="This input ID is already bound to different content.",
        )
    if isinstance(result, dict) and result.get("error") == "inactive room exchange":
        raise HTTPException(409, "The room exchange has ended.")
    if isinstance(result, dict) and result.get("error") == "input was not admitted":
        raise HTTPException(status_code=422, detail="The input was not admitted.")
    if (
        not isinstance(result, dict)
        or result.get("id") != body.id
        or not isinstance(result.get("state"), str)
    ):
        raise HTTPException(
            status_code=502, detail="The local daemon returned an invalid input result."
        )
    return {"id": body.id, "state": result["state"]}


@router.post("/{session_id}/goal-replies/poll")
async def poll_goal_reply(session_id: str, body: GoalReplyPollRequest):
    session = _get_session(session_id)
    poll = getattr(session, "poll_goal_reply", None)
    if not callable(poll):
        raise HTTPException(status_code=503, detail="Goal replies are unavailable.")
    result = await poll(body.goal_reply_id)
    if not isinstance(result, dict):
        raise HTTPException(status_code=502, detail="The local daemon returned an invalid goal reply.")
    status = result.get("status")
    if status == "pending":
        return {"status": "pending"}
    if status == "missing":
        return {"status": "missing", "message": "goal reply expired or is unavailable"}
    if (
        status != "complete"
        or not isinstance(result.get("success"), bool)
        or not isinstance(result.get("message"), str)
    ):
        raise HTTPException(
            status_code=502,
            detail="The local daemon returned an invalid goal reply.",
        )
    reply = {
        "status": "complete",
        "success": result["success"],
        "message": result["message"],
    }
    for field in ("goal_id", "goal_request_id", "request_id"):
        value = result.get(field)
        if isinstance(value, str):
            reply[field] = value
    return reply


@router.post("/{session_id}/inputs/{input_id}/cancel")
async def cancel_input(session_id: str, input_id: str):
    _person_acted(session_id, input_id)
    result = await _call_daemon(
        session_id,
        "state.chat_stream.cancel_queued_input",
        {"id": input_id},
    )
    if not isinstance(result, dict) or result.get("found") is not True:
        raise HTTPException(status_code=404, detail="Input not found")
    if result.get("cancelled") is not True:
        raise HTTPException(status_code=409, detail="Input is no longer queued")
    return {"id": input_id, "cancelled": True}


@router.post("/{session_id}/inputs/{input_id}/send-now", status_code=202)
async def send_input_now(session_id: str, input_id: str):
    _person_acted(session_id, input_id)
    result = await _call_daemon(
        session_id,
        "state.chat_stream.send_now",
        {"id": input_id},
    )
    if not isinstance(result, dict) or result.get("found") is not True:
        raise HTTPException(status_code=404, detail="Input not found")
    state = result.get("state")
    accepted = result.get("accepted")
    turn_id = result.get("turn_id")
    if (
        not isinstance(state, str)
        or state not in {"queued", "started", "joined", "ended"}
        or not isinstance(accepted, bool)
        or (turn_id is not None and (not isinstance(turn_id, str) or not turn_id))
        or (state in {"started", "joined"} and not turn_id)
    ):
        raise HTTPException(
            status_code=502, detail="The local daemon returned an invalid input state."
        )
    already_moved = state in {"started", "joined"} or (
        state == "ended" and turn_id is not None
    )
    if result.get("reason") == "dispatch_unavailable" and state == "queued":
        raise HTTPException(
            status_code=503,
            detail="Queue dispatch is unavailable; the message remains queued.",
        )
    if not accepted and not already_moved:
        detail = (
            "Input could not be sent now; it stays queued."
            if state == "queued"
            else "Input is no longer queued"
        )
        raise HTTPException(status_code=409, detail=detail)
    return JSONResponse(
        status_code=202 if accepted else 200,
        content={"id": input_id, "state": state, "turn_id": turn_id},
    )
