"""Bounded and resumable serialization of the session history mirror."""

from __future__ import annotations

import base64
import copy
import hashlib
import hmac
import json
import os
import secrets
import stat
from pathlib import Path
from typing import Any

from fastapi.encoders import jsonable_encoder

from kollabor_config.config_utils import get_config_directory

HISTORY_DEFAULT_PAGE_SIZE = 50
HISTORY_MAX_PAGE_SIZE = 100
HISTORY_MAX_PAGE_BYTES = 150_000
HISTORY_TOOL_OUTPUT_PREVIEW_BYTES = 4_096
# Metadata keys whose values are whole display lists a page never renders.
# One Claude ACP reply stores every streaming update in "acp_updates"; a
# 472 KB list re-exceeds the page byte cap after the content preview and
# 413s the whole history request (issue #482).
_HISTORY_HEAVY_METADATA_KEYS = (
    "acp_updates",
    "tool_calls",
    "xml_tool_calls",
    "provider_reasoning",
)
_CURSOR_SECRET: bytes | None = None


def load_history_cursor_secret(path: Path | None = None) -> bytes:
    """Read or create the stable per-user HMAC key for history cursors.

    The file is separate from the rotating engine bearer token: old page
    cursors remain verifiable after an engine restart. Existing malformed keys
    fail closed rather than silently rotating and invalidating cached cursors.
    """
    key_path = path or (get_config_directory() / "history-cursor.key")
    key_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(key_path, os.O_RDONLY | nofollow)
    except FileNotFoundError:
        secret = secrets.token_bytes(32)
        try:
            fd = os.open(
                key_path,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | nofollow,
                0o600,
            )
        except FileExistsError:
            fd = os.open(key_path, os.O_RDONLY | nofollow)
        else:
            with os.fdopen(fd, "wb") as key_file:
                fd = -1
                key_file.write(secret)
                key_file.flush()
                os.fsync(key_file.fileno())
            return secret

    try:
        file_stat = os.fstat(fd)
        if not stat.S_ISREG(file_stat.st_mode):
            raise RuntimeError("History cursor key must be a regular file.")
        if hasattr(os, "fchmod"):
            os.fchmod(fd, 0o600)
        else:
            os.chmod(key_path, 0o600)
        key_file = os.fdopen(fd, "rb")
        fd = -1
        with key_file:
            secret = key_file.read(33)
        if len(secret) != 32:
            raise RuntimeError(
                f"History cursor key at {key_path} must contain exactly 32 bytes."
            )
        return secret
    finally:
        # fdopen owns the descriptor after transfer; close only before transfer.
        if fd >= 0:
            os.close(fd)


def _get_cursor_secret() -> bytes:
    global _CURSOR_SECRET
    if _CURSOR_SECRET is None:
        _CURSOR_SECRET = load_history_cursor_secret()
    return _CURSOR_SECRET


class InvalidHistoryCursor(ValueError):
    """The supplied cursor is malformed or belongs to another session."""


class StaleHistoryCursor(ValueError):
    """History before the cursor boundary changed and must be refreshed."""


class HistoryPageTooLarge(ValueError):
    """Even the smallest representation of one message exceeds the page cap."""


def _canonical_bytes(value: Any) -> bytes:
    encoded = jsonable_encoder(value)
    return json.dumps(
        encoded,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical_bytes(value)).hexdigest()


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _unb64(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _encode_cursor(session_id: str, kind: str, position: int, digest: str) -> str:
    payload = _canonical_bytes(
        {
            "v": 1,
            "session": session_id,
            "kind": kind,
            "position": position,
            "digest": digest,
        }
    )
    signature = hmac.digest(_get_cursor_secret(), payload, "sha256")
    return f"{_b64(payload)}.{_b64(signature)}"


def _decode_cursor(
    cursor: str,
    session_id: str,
    kind: str,
    history: list[dict[str, Any]],
) -> tuple[int, str]:
    if not isinstance(cursor, str) or len(cursor) > 8_192 or "." not in cursor:
        raise InvalidHistoryCursor("Invalid history cursor.")
    try:
        payload_part, signature_part = cursor.split(".", 1)
        payload = _unb64(payload_part)
        signature = _unb64(signature_part)
        expected = hmac.digest(_get_cursor_secret(), payload, "sha256")
        data = json.loads(payload)
    except (ValueError, TypeError, json.JSONDecodeError) as error:
        raise InvalidHistoryCursor("Invalid history cursor.") from error
    if not hmac.compare_digest(signature, expected):
        raise InvalidHistoryCursor("Invalid history cursor.")
    if (
        data.get("v") != 1
        or data.get("session") != session_id
        or data.get("kind") != kind
    ):
        raise InvalidHistoryCursor("History cursor does not match this request.")
    position = data.get("position")
    if not isinstance(position, int) or position < 0 or position > len(history):
        raise StaleHistoryCursor("History changed. Refresh recent messages and retry.")
    if kind == "page":
        current_digest = _digest(history[:position])
    else:
        if position >= len(history):
            raise StaleHistoryCursor(
                "Tool output changed. Refresh recent messages and retry."
            )
        current_digest = _digest(history[position])
    if not hmac.compare_digest(str(data.get("digest", "")), current_digest):
        raise StaleHistoryCursor("History changed. Refresh recent messages and retry.")
    return position, current_digest


def _page_cursor(session_id: str, history: list[dict[str, Any]], position: int) -> str:
    return _encode_cursor(session_id, "page", position, _digest(history[:position]))


def _metadata_without_diffs(metadata: dict[str, Any]) -> dict[str, Any]:
    """Drop the full-file ``diffs`` lists the page never renders.

    A single file_edit stores the whole before/after text of each edited
    file in ``diffs``; one large file can exceed the page byte cap on its
    own. The compact previews stay: ``diff_info`` numbers and the entry
    text are kept, and ``resolve_history_output`` never serves diffs, so
    no fetch reference is needed for what is dropped here.
    """

    def _drop_diffs(mapping: dict[str, Any]) -> dict[str, Any]:
        return {key: value for key, value in mapping.items() if key != "diffs"}

    stripped = _drop_diffs(metadata)
    tool_result = stripped.get("tool_result")
    if isinstance(tool_result, dict):
        tool_result = dict(tool_result)
        inner = tool_result.get("metadata")
        if isinstance(inner, dict):
            tool_result["metadata"] = _drop_diffs(inner)
        stripped["tool_result"] = tool_result
    batch = stripped.get("xml_tool_results")
    if isinstance(batch, list):
        entries: list[Any] = []
        for entry in batch:
            if isinstance(entry, dict):
                entry = dict(entry)
                inner = entry.get("metadata")
                if isinstance(inner, dict):
                    entry["metadata"] = _drop_diffs(inner)
            entries.append(entry)
        stripped["xml_tool_results"] = entries
    return stripped


def _slim_page_metadata(metadata: dict[str, Any]) -> dict[str, Any]:
    """Drop heavyweight display lists a truncated page message cannot carry.

    ``_truncated_message`` shrinks content to a preview, but oversized
    metadata would keep the message over the page byte cap and fail the
    whole history request. A truncated page message is light by
    construction: each heavy list is replaced by a count marker and the
    originals stay in the stored history, where the TUI keeps full form.
    """
    slimmed = dict(metadata)
    for key in _HISTORY_HEAVY_METADATA_KEYS:
        value = slimmed.pop(key, None)
        if isinstance(value, list) and value:
            slimmed[f"{key}_dropped"] = len(value)
    return slimmed


def _is_tool_result_message(message: dict[str, Any]) -> bool:
    """The messages the web UI renders as a tool result card.

    Exactly two shapes exist on the wire: native tool results
    (``role == "tool"``) and the batched XML results message
    (``role == "user"`` with ``tool_output_batch`` metadata). The web UI
    keys its tool cards on the same two conditions.
    """
    if message.get("role") == "tool":
        return True
    metadata = message.get("metadata")
    return isinstance(metadata, dict) and metadata.get("tool_output_batch") is True


def _page_candidate(
    session_id: str, history: list[dict[str, Any]], index: int, tool_preview: bool
) -> dict[str, Any]:
    """Copy one message for a page; with ``tool_preview``, heavy tool output defers.

    Tool calls must load light: a tool result whose content exceeds the
    preview budget pages as the same preview + output reference an
    over-cap message gets, even when the page has room for the full text.
    The full output still comes from ``/history/output``.
    """
    message = history[index]
    if tool_preview and _is_tool_result_message(message):
        content = message.get("content", "")
        content_bytes = (
            content.encode("utf-8")
            if isinstance(content, str)
            else _canonical_bytes(content)
        )
        if len(content_bytes) > HISTORY_TOOL_OUTPUT_PREVIEW_BYTES:
            return _truncated_message(session_id, history, index)
    return _copy_for_page(message)


def _copy_for_page(message: dict[str, Any]) -> dict[str, Any]:
    page = copy.deepcopy(message)
    metadata = page.get("metadata")
    if isinstance(metadata, dict):
        page["metadata"] = _metadata_without_diffs(metadata)
    return page


def _truncated_message(
    session_id: str, history: list[dict[str, Any]], index: int
) -> dict[str, Any]:
    """Shrink one over-cap message of any role to a preview plus a ref.

    Oversized single messages are not limited to tool results, so the page
    answers with a bounded preview and an output reference instead of a
    page-too-large error; ``resolve_history_output`` serves the original
    content for every role.
    """
    source = history[index]
    content = source.get("content", "")
    content_bytes = (
        content.encode("utf-8")
        if isinstance(content, str)
        else _canonical_bytes(content)
    )
    preview = content_bytes[:HISTORY_TOOL_OUTPUT_PREVIEW_BYTES].decode("utf-8", "ignore")
    shown = "tool output" if _is_tool_result_message(source) else "message"
    message = copy.deepcopy(
        {key: value for key, value in source.items() if key not in {"content", "metadata"}}
    )
    message["content"] = (
        preview
        + f"\n\n[Showing the first {HISTORY_TOOL_OUTPUT_PREVIEW_BYTES // 1024} KB"
        f" of this {shown}.]"
    )
    source_metadata = source.get("metadata")
    metadata = _metadata_without_diffs(source_metadata) if isinstance(source_metadata, dict) else {}
    metadata = {
        key: value
        for key, value in metadata.items()
        if key not in _HISTORY_HEAVY_METADATA_KEYS
    }
    for key in _HISTORY_HEAVY_METADATA_KEYS:
        value = source_metadata.get(key) if isinstance(source_metadata, dict) else None
        if isinstance(value, list) and value:
            metadata[f"{key}_dropped"] = len(value)
    metadata = copy.deepcopy(metadata)
    metadata["history_output_truncated"] = True
    metadata["history_output_bytes"] = len(content_bytes)
    metadata["history_output_ref"] = _encode_cursor(
        session_id, "output", index, _digest(history[index])
    )
    message["metadata"] = _slim_page_metadata(metadata)
    return message


def _response(
    session_id: str,
    history: list[dict[str, Any]],
    messages: list[dict[str, Any]],
    start: int,
    end: int,
    base_payload: dict[str, Any],
    older_cursor: str | None,
    newer_cursor: str,
) -> dict[str, Any]:
    result = dict(base_payload)
    result.update(
        {
            "session_id": session_id,
            "history": messages,
            "total_messages": len(history),
            "start_index": start,
            "end_index": end,
            "has_more_older": start > 0,
            "older_cursor": older_cursor,
            "newer_cursor": newer_cursor,
            "has_more_newer": end < len(history),
        }
    )
    return result


def build_history_page(
    session_id: str,
    history: list[dict[str, Any]],
    *,
    limit: int | None = None,
    before: str | None = None,
    after: str | None = None,
    base_payload: dict[str, Any] | None = None,
    byte_limit: int = HISTORY_MAX_PAGE_BYTES,
    tool_output_preview: bool = False,
) -> dict[str, Any]:
    """Return a chronological page while bounding count and JSON wire bytes.

    With `tool_output_preview`, every tool result over the preview budget
    pages as a preview plus an output reference (the chat loads light and
    fetches a tool's full output when it is expanded); without it, a tool
    result stays whole unless it alone exceeds the page cap.

    `before` pages toward older messages; `after` fetches messages appended
    since a cached cursor. Cursors are session-bound and validate the history
    prefix, so appends are safe while rewrites/compaction become typed stale
    cursor errors.
    """
    if before and after:
        raise InvalidHistoryCursor("Use either before or after, not both.")
    if byte_limit <= 0:
        raise ValueError("History page byte limit must be positive.")
    byte_limit = min(byte_limit, HISTORY_MAX_PAGE_BYTES)
    requested_limit = HISTORY_DEFAULT_PAGE_SIZE if limit is None else int(limit)
    page_limit = max(1, min(requested_limit, HISTORY_MAX_PAGE_SIZE))
    original = history
    base = dict(base_payload or {})

    def encoded_page_size(start: int, message_bytes: int, message_count: int) -> int:
        older_cursor = (
            _encode_cursor(session_id, "page", start, "0" * 64) if start > 0 else None
        )
        envelope = dict(base)
        envelope.update(
            {
                "session_id": session_id,
                "history": [],
                "total_messages": len(original),
                "start_index": start,
                "end_index": page_end,
                "has_more_older": start > 0,
                "older_cursor": older_cursor,
                "newer_cursor": newer_cursor,
                "has_more_newer": page_end < len(original),
            }
        )
        return (
            len(_canonical_bytes(envelope))
            - 2
            + message_bytes
            + max(0, message_count - 1)
        )

    if after:
        start, _ = _decode_cursor(after, session_id, "page", original)
        # On cache refresh the caller needs the latest slice of new messages,
        # not an arbitrarily long backlog after the cached cursor. Older
        # appended pages remain reachable through the returned before cursor.
        minimum_start = max(start, len(original) - page_limit)
        page_end = len(original)
        newer_cursor = _page_cursor(session_id, original, page_end)
        page_start = page_end
        reversed_selected: list[dict[str, Any]] = []
        selected_bytes = 0
        for index in range(len(original) - 1, minimum_start - 1, -1):
            if len(reversed_selected) >= page_limit:
                break
            candidate = _page_candidate(
                session_id, original, index, tool_output_preview
            )
            next_start = index
            candidate_bytes = len(_canonical_bytes(candidate))
            proposed_bytes = selected_bytes + candidate_bytes
            proposed_count = len(reversed_selected) + 1
            if encoded_page_size(next_start, proposed_bytes, proposed_count) > byte_limit:
                if not reversed_selected:
                    candidate = _truncated_message(session_id, original, index)
                    candidate_bytes = len(_canonical_bytes(candidate))
                if encoded_page_size(next_start, candidate_bytes, 1) > byte_limit:
                    if not reversed_selected:
                        raise HistoryPageTooLarge(
                            "One history message exceeds the page byte cap."
                        )
                    break
            reversed_selected.append(candidate)
            selected_bytes += candidate_bytes
            page_start = next_start
        selected = list(reversed(reversed_selected))
    else:
        page_end = (
            len(original)
            if before is None
            else _decode_cursor(before, session_id, "page", original)[0]
        )
        newer_cursor = _page_cursor(session_id, original, page_end)
        indexes = range(page_end - 1, -1, -1)
        reversed_selected: list[dict[str, Any]] = []
        selected_bytes = 0
        page_start = page_end
        for index in indexes:
            if len(reversed_selected) >= page_limit:
                break
            candidate = _page_candidate(
                session_id, original, index, tool_output_preview
            )
            next_start = index
            candidate_bytes = len(_canonical_bytes(candidate))
            proposed_bytes = selected_bytes + candidate_bytes
            proposed_count = len(reversed_selected) + 1
            if encoded_page_size(next_start, proposed_bytes, proposed_count) > byte_limit:
                if not reversed_selected:
                    candidate = _truncated_message(session_id, original, index)
                    candidate_bytes = len(_canonical_bytes(candidate))
                if encoded_page_size(next_start, candidate_bytes, 1) > byte_limit:
                    if not reversed_selected:
                        raise HistoryPageTooLarge(
                            "One history message exceeds the page byte cap."
                        )
                    break
            reversed_selected.append(candidate)
            selected_bytes += candidate_bytes
            page_start = next_start
        selected = list(reversed(reversed_selected))

    if not selected and original and (before or after):
        # An exhausted cursor is a valid empty page; the cursor itself has
        # already passed signature and snapshot validation.
        pass
    older_cursor = (
        _page_cursor(session_id, original, page_start) if page_start > 0 else None
    )
    result = _response(
        session_id,
        original,
        selected,
        page_start,
        page_end,
        base,
        older_cursor,
        newer_cursor,
    )
    if len(_canonical_bytes(result)) > byte_limit:
        raise HistoryPageTooLarge("History page metadata exceeds the byte cap.")
    return result


def resolve_history_output(
    session_id: str, history: list[dict[str, Any]], reference: str
) -> Any:
    """Fetch one deferred tool result after checking its snapshot reference."""
    index, _ = _decode_cursor(reference, session_id, "output", history)
    return copy.deepcopy(history[index].get("content"))


def resolve_history_metadata(
    session_id: str, history: list[dict[str, Any]], reference: str
) -> dict[str, Any]:
    """Fetch one message's full metadata after checking its snapshot reference.

    Page slimming drops heavy metadata lists (acp_updates, tool_calls, ...)
    from the served page, but the slimmed entry keeps its signed reference so
    a client can load the original metadata on demand (issue #522).
    """
    index, _ = _decode_cursor(reference, session_id, "output", history)
    metadata = history[index].get("metadata")
    return copy.deepcopy(metadata) if isinstance(metadata, dict) else {}
