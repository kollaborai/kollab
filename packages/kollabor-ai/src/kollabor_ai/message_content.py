"""Shared message-content normalization and provider serialization.

User-facing clients may submit text plus image parts.  Conversation history
must remain JSON-safe and must not retain image bytes, data URLs, or local file
paths, so pasted images are kept in a bounded in-memory store and represented
by opaque media IDs until a provider request is built.
"""

from __future__ import annotations

import base64
import binascii
import io
import re
import struct
import uuid
import wave
from typing import Any, Callable, Iterable, Mapping, Optional

MessagePart = dict[str, Any]
MessageContent = str | list[MessagePart]
MediaResolver = Callable[[str], Optional[str]]

DEFAULT_MAX_IMAGE_BYTES = 10 * 1024 * 1024
DEFAULT_MAX_TOTAL_IMAGE_BYTES = 20 * 1024 * 1024
_DATA_URI_PREFIX = re.compile(r"^data:(image/[a-z0-9.+-]+);base64$", re.I)
_BASE64 = re.compile(r"^[A-Za-z0-9+/]*={0,2}$")
_IMAGE_DATA_URL = re.compile(r"data:image/[a-z0-9.+-]+;base64,[A-Za-z0-9+/=]+", re.I)
_AUDIO_DATA_URL = re.compile(
    r"data:audio/[a-z0-9.+-]+(?:;[a-z0-9._+-]+=[a-z0-9._+-]+)*;base64,[A-Za-z0-9+/=\r\n]+",
    re.I,
)


class MessageContentError(ValueError):
    """Raised when a message contains an unsupported or unsafe content part."""


def _parse_image_data_url(value: str) -> tuple[str, bytes]:
    """Validate and decode an image data URL without retaining its bytes."""
    prefix, separator, encoded = value.partition(",")
    match = _DATA_URI_PREFIX.fullmatch(prefix.strip())
    if not separator or match is None:
        raise MessageContentError(
            "image content must be a base64 data URL or an HTTPS URL"
        )

    encoded = "".join(encoded.split())
    if not encoded or not _BASE64.fullmatch(encoded) or len(encoded) % 4:
        raise MessageContentError("image data URL contains invalid base64")
    try:
        decoded = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise MessageContentError("image data URL contains invalid base64") from exc
    if not decoded:
        raise MessageContentError("image data URL is empty")
    return match.group(1).lower(), decoded


def _is_image_data_url(value: str) -> bool:
    return value.lower().startswith("data:image/")


class EphemeralImageStore:
    """Bounded, process-local storage for pasted image data URLs."""

    def __init__(
        self,
        max_image_bytes: int = DEFAULT_MAX_IMAGE_BYTES,
        max_total_bytes: int = DEFAULT_MAX_TOTAL_IMAGE_BYTES,
    ) -> None:
        self.max_image_bytes = max_image_bytes
        self.max_total_bytes = max_total_bytes
        self._images: dict[str, tuple[str, bytes]] = {}
        self._total_bytes = 0

    def add_data_url(self, value: str) -> str:
        """Store a validated image data URL and return an opaque media ID."""
        if not isinstance(value, str):
            raise MessageContentError("image data must be a string")
        media_type, decoded = _parse_image_data_url(value)
        if len(decoded) > self.max_image_bytes:
            if self.max_image_bytes >= 1024 * 1024:
                limit = f"{self.max_image_bytes // (1024 * 1024)} MB"
            else:
                limit = f"{self.max_image_bytes} byte"
            raise MessageContentError(f"image exceeds the {limit} limit")
        if self._total_bytes + len(decoded) > self.max_total_bytes:
            raise MessageContentError(
                "image attachments exceed the session memory limit"
            )

        media_id = f"img_{uuid.uuid4().hex}"
        self._images[media_id] = (media_type, decoded)
        self._total_bytes += len(decoded)
        return media_id

    def resolve(self, media_id: str) -> Optional[str]:
        """Return a provider-ready data URL for a live media ID."""
        stored = self._images.get(media_id)
        if stored is None:
            return None
        media_type, decoded = stored
        encoded = base64.b64encode(decoded).decode("ascii")
        return f"data:{media_type};base64,{encoded}"

    def clear(self) -> None:
        """Release all session media."""
        self._images.clear()
        self._total_bytes = 0

    def remove(self, media_id: str) -> None:
        """Release one image, used to roll back a failed normalization."""
        stored = self._images.pop(media_id, None)
        if stored is not None:
            self._total_bytes -= len(stored[1])

    @property
    def count(self) -> int:
        return len(self._images)

    @property
    def total_bytes(self) -> int:
        return self._total_bytes


class EphemeralAudioStore:
    """Bounded session storage for validated, uncompressed WAV tool results."""

    def __init__(self, max_audio_bytes: int = 10 * 1024 * 1024, max_total_bytes: int = 20 * 1024 * 1024):
        self.max_audio_bytes = max_audio_bytes
        self.max_total_bytes = max_total_bytes
        self._clips: dict[str, bytes] = {}
        self._total_bytes = 0

    def add_base64(self, encoded: str, media_type: str) -> str:
        if not isinstance(media_type, str) or media_type.lower() != "audio/wav" or not isinstance(encoded, str):
            raise MessageContentError("unsupported MCP audio format")
        if len(encoded) > 4 * ((self.max_audio_bytes + 2) // 3):
            raise MessageContentError("audio exceeds the session limit")
        try:
            data = base64.b64decode(encoded, validate=True)
            if not data or len(data) > self.max_audio_bytes:
                raise ValueError
            with wave.open(io.BytesIO(data), "rb") as clip:
                rate, frames = clip.getframerate(), clip.getnframes()
                channels, width = clip.getnchannels(), clip.getsampwidth()
                if rate <= 0 or frames <= 0 or channels <= 0 or width <= 0 or frames > rate * 1200:
                    raise ValueError
                decoded_size = frames * channels * width
                if decoded_size > len(data) or len(clip.readframes(frames)) != decoded_size:
                    raise ValueError
        except (binascii.Error, EOFError, OverflowError, RuntimeError, struct.error, ValueError, wave.Error) as exc:
            raise MessageContentError("invalid or overlong MCP WAV audio") from exc
        if self._total_bytes + len(data) > self.max_total_bytes or self.count >= 64:
            raise MessageContentError("audio exceeds the session limit")
        media_id = f"aud_{uuid.uuid4().hex}"
        self._clips[media_id] = data
        self._total_bytes += len(data)
        return media_id

    def resolve(self, media_id: str) -> Optional[str]:
        data = self._clips.get(media_id)
        return f"data:audio/wav;base64,{base64.b64encode(data).decode('ascii')}" if data else None

    def clear(self) -> None:
        self._clips.clear()
        self._total_bytes = 0

    @property
    def count(self) -> int:
        return len(self._clips)


def _canonical_source(source: Mapping[str, Any]) -> MessagePart:
    kind = str(source.get("kind") or "").strip().lower()
    if kind == "managed_upload":
        media_id = source.get("media_id")
        if not isinstance(media_id, str) or not media_id:
            raise MessageContentError("managed image source is missing media_id")
        result: MessagePart = {"kind": kind, "media_id": media_id}
        media_type = source.get("media_type")
        if isinstance(media_type, str) and media_type:
            result["media_type"] = media_type
        return result
    if kind == "url":
        url = source.get("url")
        if not isinstance(url, str) or not url.lower().startswith("https://"):
            raise MessageContentError("image URLs must use HTTPS")
        return {"kind": kind, "url": url}
    if kind == "provider_file":
        file_id = source.get("file_id")
        if not isinstance(file_id, str) or not file_id:
            raise MessageContentError("provider image source is missing file_id")
        return {"kind": kind, "file_id": file_id}
    raise MessageContentError(f"unsupported image source kind: {kind or 'unknown'}")


def _canonical_image_part(
    part: Mapping[str, Any],
    store: EphemeralImageStore,
    created_media_ids: list[str],
) -> MessagePart:
    raw_image = part.get("image")
    source = part.get("source")

    if isinstance(source, Mapping):
        canonical_source = _canonical_source(source)
    elif isinstance(raw_image, str) and _is_image_data_url(raw_image):
        media_type, _ = _parse_image_data_url(raw_image)
        media_id = store.add_data_url(raw_image)
        created_media_ids.append(media_id)
        canonical_source = {
            "kind": "managed_upload",
            "media_id": media_id,
            "media_type": media_type,
        }
    elif isinstance(raw_image, str) and raw_image.lower().startswith("https://"):
        canonical_source = {"kind": "url", "url": raw_image}
    elif isinstance(raw_image, str) and raw_image.lower().startswith(
        ("http://", "https://")
    ):
        raise MessageContentError("image URLs must use HTTPS")
    elif isinstance(raw_image, str) and raw_image.lower().startswith("data:"):
        raise MessageContentError("image content must be a base64 image data URL")
    else:
        raise MessageContentError(
            "image part must contain a base64 image data URL or an HTTPS URL"
        )

    normalized: MessagePart = {"type": "image", "source": canonical_source}
    detail = part.get("detail")
    if detail in ("auto", "low", "high"):
        normalized["detail"] = detail
    return normalized


def normalize_message_content(
    content: Any,
    store: EphemeralImageStore,
) -> MessageContent:
    """Normalize client content into text or canonical JSON-safe parts."""
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        raise MessageContentError("message content must be text or a list of parts")

    normalized: list[MessagePart] = []
    has_image = False
    created_media_ids: list[str] = []
    try:
        for part in content:
            if not isinstance(part, Mapping):
                raise MessageContentError("message parts must be objects")
            part_type = str(part.get("type") or "").strip().lower()
            if part_type == "text":
                text = part.get("text")
                if not isinstance(text, str):
                    raise MessageContentError("text part is missing text")
                normalized.append({"type": "text", "text": text})
            elif part_type == "image":
                normalized.append(_canonical_image_part(part, store, created_media_ids))
                has_image = True
            else:
                raise MessageContentError(
                    f"unsupported user message part: {part_type or 'unknown'}"
                )
    except Exception:
        for media_id in created_media_ids:
            store.remove(media_id)
        raise

    if not has_image:
        return "\n".join(part["text"] for part in normalized)
    return normalized


def contains_image_content(content: Any) -> bool:
    """Return whether content contains an image part."""
    return isinstance(content, list) and any(
        isinstance(part, Mapping) and part.get("type") == "image" for part in content
    )


def content_to_text(content: Any) -> str:
    """Render content for logs, terminal output, validation, and context hooks."""
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return str(content or "")

    rendered: list[str] = []
    image_index = 0
    for part in content:
        if not isinstance(part, Mapping):
            continue
        part_type = part.get("type")
        if part_type in ("text", "reasoning"):
            text = part.get("text")
            if isinstance(text, str) and text:
                rendered.append(text)
        elif part_type == "image":
            image_index += 1
            rendered.append(f"[image{image_index}]")
    return "\n".join(rendered)


def tool_result_text(content: Any) -> str:
    """Describe media that cannot be sent in this provider's tool result."""
    if not isinstance(content, list):
        return content_to_text(content)
    text = "\n".join(
        str(part.get("text") or "") if part.get("type") == "text"
        else "[MCP audio unavailable to this model.]" if part.get("type") == "audio"
        else "[MCP image unavailable to this model.]"
        for part in content if isinstance(part, Mapping)
    )
    if contains_image_content(content):
        text = "[image unavailable]\n" + text
    if any(isinstance(part, Mapping) and part.get("type") == "audio" for part in content):
        text = "[audio unavailable]\n" + text
    return text


def serialize_tool_image_content(
    content: MessageContent,
    serializer: Callable[[MessageContent, Optional[MediaResolver]], str | list[MessagePart]],
    resolver: Optional[MediaResolver],
    supports_images: bool,
    supports_audio: bool = False,
) -> str | list[MessagePart]:
    """Resolve tool media only for compatible providers, degrading expired refs safely."""
    if not isinstance(content, list):
        return content_to_text(content)
    if not supports_images and not supports_audio:
        return tool_result_text(content)
    output: list[MessagePart] = []
    for part in content:
        try:
            if not isinstance(part, Mapping):
                raise MessageContentError("unsupported tool content part")
            if part.get("type") == "audio":
                if not supports_audio:
                    raise MessageContentError("audio is unsupported")
                reference, _ = _resolve_image_reference(part, resolver)
                if not isinstance(reference, str) or not reference.startswith("data:audio/wav;base64,"):
                    raise MessageContentError("audio is unavailable")
                serialized = [{"type": "input_audio", "audio_url": reference, "format": {"type": "audio/wav"}}]
            elif part.get("type") == "image" and not supports_images:
                raise MessageContentError("image is unsupported")
            else:
                serialized = serializer([part], resolver)
        except MessageContentError:
            media = "audio" if isinstance(part, Mapping) and part.get("type") == "audio" else "image"
            serialized = serializer([{"type": "text", "text": f"[MCP {media} unavailable to this model.]"}], resolver)
        if isinstance(serialized, list):
            output.extend(serialized)
    return output


def chat_stream_parts(
    content: Any,
    *,
    persist_managed_upload: Callable[[str], Optional[str]] | None = None,
) -> list[dict[str, Any]]:
    """Build JSON-safe chat-row parts, replacing managed bytes with durable refs.

    Provider file IDs and inline image payloads are deliberately omitted. A
    managed upload is displayable only when the caller can persist it behind
    the authenticated media route.
    """
    if isinstance(content, str):
        return [{"type": "text", "text": content}] if content else []
    if not isinstance(content, list):
        return []

    parts: list[dict[str, Any]] = []
    for item in content:
        if not isinstance(item, dict):
            continue
        if item.get("type") == "text":
            text = item.get("text")
            if isinstance(text, str) and text:
                parts.append({"type": "text", "text": text})
            continue
        if item.get("type") not in {"image", "image_url"}:
            continue
        source = item.get("source")
        url = None
        if isinstance(source, dict):
            if source.get("kind") == "url":
                url = source.get("url")
            elif source.get("kind") == "managed_upload":
                media_id = source.get("media_id")
                if isinstance(media_id, str) and callable(persist_managed_upload):
                    url = persist_managed_upload(media_id)
        if url is None and item.get("type") == "image_url":
            image_url = item.get("image_url")
            url = image_url.get("url") if isinstance(image_url, dict) else image_url
        if url is None:
            url = item.get("image")
        if isinstance(url, str) and url.lower().startswith(("https://", "/media/")):
            parts.append({"type": "image", "url": url})
    return parts


def combine_message_contents(contents: Iterable[MessageContent]) -> MessageContent:
    """Combine queued messages while retaining image parts."""
    values = list(contents)
    if not any(isinstance(value, list) for value in values):
        return "\n".join(value for value in values if isinstance(value, str))

    parts: list[MessagePart] = []
    for value in values:
        if isinstance(value, str):
            if value:
                parts.append({"type": "text", "text": value})
        else:
            parts.extend(value)
    return parts


def prepend_text(prefix: str, content: MessageContent) -> MessageContent:
    """Prepend runtime context without flattening image content."""
    if not prefix:
        return content
    if isinstance(content, str):
        return prefix + content
    return [{"type": "text", "text": prefix}, *content]


def _resolve_image_reference(
    part: Mapping[str, Any], resolver: Optional[MediaResolver]
) -> tuple[str | dict[str, str], Mapping[str, Any]]:
    source = part.get("source")
    if not isinstance(source, Mapping):
        raise MessageContentError("image part is missing its canonical source")
    kind = source.get("kind")
    if kind == "managed_upload":
        media_id = source.get("media_id")
        if not isinstance(media_id, str) or resolver is None:
            raise MessageContentError("managed image is no longer available")
        resolved = resolver(media_id)
        if not resolved:
            raise MessageContentError("managed image is no longer available")
        return resolved, source
    if kind == "url":
        url = source.get("url")
        if not isinstance(url, str) or not url.lower().startswith("https://"):
            raise MessageContentError("image URLs must use HTTPS")
        return url, source
    if kind == "provider_file":
        file_id = source.get("file_id")
        if not isinstance(file_id, str) or not file_id:
            raise MessageContentError("provider image source is missing file_id")
        return {"file_id": file_id}, source
    raise MessageContentError(f"unsupported image source kind: {kind or 'unknown'}")


def serialize_openai_chat_content(
    content: MessageContent,
    resolver: Optional[MediaResolver] = None,
) -> str | list[MessagePart]:
    """Serialize canonical content for OpenAI-compatible Chat Completions."""
    if isinstance(content, str):
        return content
    output: list[MessagePart] = []
    for part in content:
        if part.get("type") == "text":
            output.append({"type": "text", "text": str(part.get("text") or "")})
        elif part.get("type") == "image":
            reference, source = _resolve_image_reference(part, resolver)
            if not isinstance(reference, str):
                raise MessageContentError(
                    "Chat Completions images require a URL or data URL"
                )
            image_url: MessagePart = {"url": reference}
            detail = part.get("detail")
            if detail in ("auto", "low", "high"):
                image_url["detail"] = detail
            output.append({"type": "image_url", "image_url": image_url})
        else:
            raise MessageContentError("unsupported canonical content part")
    return output


def serialize_openai_responses_content(
    content: MessageContent,
    resolver: Optional[MediaResolver] = None,
) -> str | list[MessagePart]:
    """Serialize canonical content for the OpenAI Responses API."""
    if isinstance(content, str):
        return content
    output: list[MessagePart] = []
    for part in content:
        if part.get("type") == "text":
            output.append({"type": "input_text", "text": str(part.get("text") or "")})
        elif part.get("type") == "image":
            reference, _ = _resolve_image_reference(part, resolver)
            image_part: MessagePart = {"type": "input_image"}
            if isinstance(reference, str):
                image_part["image_url"] = reference
            else:
                image_part.update(reference)
            detail = part.get("detail")
            if detail in ("auto", "low", "high"):
                image_part["detail"] = detail
            output.append(image_part)
        else:
            raise MessageContentError("unsupported canonical content part")
    return output


def serialize_anthropic_content(
    content: MessageContent,
    resolver: Optional[MediaResolver] = None,
) -> str | list[MessagePart]:
    """Serialize canonical content for Anthropic's content-block API."""
    if isinstance(content, str):
        return content
    output: list[MessagePart] = []
    for part in content:
        if part.get("type") == "text":
            output.append({"type": "text", "text": str(part.get("text") or "")})
        elif part.get("type") == "image":
            reference, _ = _resolve_image_reference(part, resolver)
            if not isinstance(reference, str):
                raise MessageContentError("Anthropic images require a URL or data URL")
            if _is_image_data_url(reference):
                media_type, decoded = _parse_image_data_url(reference)
                output.append(
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": media_type,
                            "data": base64.b64encode(decoded).decode("ascii"),
                        },
                    }
                )
            else:
                output.append(
                    {"type": "image", "source": {"type": "url", "url": reference}}
                )
        else:
            raise MessageContentError("unsupported canonical content part")
    return output


def serialize_gemini_parts(
    content: MessageContent,
    resolver: Optional[MediaResolver] = None,
) -> list[MessagePart]:
    """Serialize canonical content for Gemini ``contents[].parts``."""
    if isinstance(content, str):
        return [{"text": content}]
    output: list[MessagePart] = []
    for part in content:
        if part.get("type") == "text":
            output.append({"text": str(part.get("text") or "")})
        elif part.get("type") == "image":
            reference, source = _resolve_image_reference(part, resolver)
            if isinstance(reference, str) and _is_image_data_url(reference):
                media_type, decoded = _parse_image_data_url(reference)
                output.append(
                    {
                        "inline_data": {
                            "mime_type": media_type,
                            "data": base64.b64encode(decoded).decode("ascii"),
                        }
                    }
                )
            elif source.get("kind") == "provider_file" and isinstance(reference, dict):
                output.append(
                    {
                        "file_data": {
                            "file_uri": reference["file_id"],
                            "mime_type": source.get("media_type", "image/*"),
                        }
                    }
                )
            else:
                raise MessageContentError(
                    "Gemini images require a pasted data URL or provider file"
                )
        else:
            raise MessageContentError("unsupported canonical content part")
    return output


def redact_media_data(value: Any) -> Any:
    """Copy a payload while replacing provider-ready image and audio bytes."""
    if isinstance(value, str):
        if _is_image_data_url(value):
            return "[image data redacted]"
        if value.lower().startswith("data:audio/"):
            return "[audio data redacted]"
        value = _IMAGE_DATA_URL.sub("[image data redacted]", value)
        return _AUDIO_DATA_URL.sub("[audio data redacted]", value)
    if isinstance(value, list):
        return [redact_media_data(item) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_media_data(item) for item in value)
    if isinstance(value, dict):
        media_type = value.get("media_type") or value.get("mime_type") or value.get("mimeType")
        image_data = isinstance(media_type, str) and media_type.lower().startswith("image/")
        audio_data = isinstance(media_type, str) and media_type.lower().startswith("audio/")
        return {
            key: (
                "[image data redacted]" if key == "data" and image_data
                else "[audio data redacted]" if key == "data" and audio_data
                else redact_media_data(item)
            )
            for key, item in value.items()
        }
    return value



def redact_error_media(value: Any) -> Any:
    """Withhold untrusted diagnostics during image-goal provider requests."""
    from kollabor_ai.goal_image_scope import goal_image_diagnostics_active

    if goal_image_diagnostics_active():
        return "[provider error details withheld for image request]"
    return redact_media_data(value)


def safe_provider_error_code(value: Any) -> str | None:
    """Keep known machine codes without exposing provider-supplied content."""
    if not value:
        return None
    from kollabor_ai.goal_image_scope import goal_image_diagnostics_active

    code = str(value)
    if not goal_image_diagnostics_active():
        return str(redact_media_data(code))
    known = {
        "authentication_error", "rate_limit_error", "insufficient_quota", "timeout",
        "connection_error",
        "transient_http_409", "invalid_request", "not_found", "vision_not_supported",
        "context_length_exceeded", "context_window_exceeded", "model_context_window_exceeded",
        "empty_response", "malformed_stream_event",
    }
    return code if code in known or re.fullmatch(r"server_error_5[0-9]{2}", code) else "image_request_error"
