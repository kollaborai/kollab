"""Custom OpenAI-compatible provider for local LLMs and custom endpoints.

Supports any OpenAI-compatible API (vLLM, Ollama, LM Studio, etc.).
"""

import asyncio
import json
import logging
from typing import Any, AsyncIterator, Dict, List, Literal, Optional
from urllib.parse import urlsplit

import aiohttp
from pydantic import field_validator

from ..goal_image_scope import safe_goal_error_cause
from ..message_content import serialize_openai_chat_content, tool_result_text
from .base import LLMProvider
from .errors import (
    APIConnectionError,
    APIFormatMismatchError,
    APITimeoutError,
    EmptyResponseError,
    map_http_status_error,
)
from .message_sanitizer import strip_local_message_metadata
from .models import (
    ProviderConfig,
    ProviderType,
    StreamingResponse,
    TextContent,
    TextDelta,
    ToolCallDelta,
    ToolUseContent,
    UnifiedResponse,
    UsageInfo,
)
from .registry import ProviderRegistry
from .transformers import (
    _openai_cache_tokens,
    chat_provider_reasoning,
    replay_reasoning_content,
)
from .tuning import EffortStyle, effort_params, sampling_params

logger = logging.getLogger(__name__)


def _provider_error_code(error_text: str) -> Optional[str]:
    """Extract the structured code from an OpenAI-compatible error body."""
    try:
        body = json.loads(error_text)
    except (TypeError, ValueError):
        return None
    if not isinstance(body, dict):
        return None
    error = body.get("error")
    if not isinstance(error, dict):
        return None
    code = error.get("code")
    return code if isinstance(code, str) else None


def _coerce_sse_object(data: Any, provider_name: str) -> Dict[str, Any]:
    """Require an SSE payload object; type the mismatch at the boundary.

    Gateways occasionally emit a bare string (or array) as an SSE ``data:``
    line. Parsing it as a chunk would raise ``AttributeError`` deep in the
    loop, which the queue used to detect by matching that rendered text.
    The typed error carries the classification instead (#720).
    """
    if not isinstance(data, dict):
        raise APIFormatMismatchError(
            "Custom API SSE data line is not a JSON object", provider_name,
        )
    _validate_openai_shapes(data, provider_name)
    return data


def _validate_tool_calls(
    tool_calls: Any, provider_name: str, *, require_complete: bool
) -> None:
    """Validate a tool_calls array's shape (#754).

    Both parsers iterate ``tool_calls`` directly, so a scalar leaks an
    untyped TypeError; non-object elements crash the per-item accessors
    (``tool_call["function"]`` subscript on the non-stream side,
    ``tool_delta.get(...)`` on the SSE side); a non-object ``function``
    crashes both. An explicit ``function: null`` is not a missing key, so
    the ``.get("function", {})`` default does not cover it.

    ``require_complete`` (non-stream ``message`` variant) demands the values
    ``ToolUseContent`` takes: ``id`` and ``function.name`` strings, and
    ``function.arguments`` a string or object. A missing or null value is
    typed here, not left to Pydantic. Streaming ``delta`` tool calls legally
    omit them on continuation chunks (which carry only
    ``function.arguments``), so the SSE variant checks only the values
    present: null passes, and any other non-string fails, since
    ``ToolCallDelta`` takes ``Optional[str]``.
    """
    if not isinstance(tool_calls, list):
        raise APIFormatMismatchError(
            "Custom API 'tool_calls' is not a list", provider_name,
        )
    for item in tool_calls:
        if not isinstance(item, dict):
            raise APIFormatMismatchError(
                "Custom API tool_calls element is not an object",
                provider_name,
            )
        if "function" in item and not isinstance(item["function"], dict):
            raise APIFormatMismatchError(
                "Custom API tool call 'function' is not an object",
                provider_name,
            )
        function = item.get("function") or {}
        tool_id = item.get("id")
        name = function.get("name")
        arguments = function.get("arguments")
        if require_complete:
            if not isinstance(tool_id, str):
                raise APIFormatMismatchError(
                    "Custom API tool call 'id' is missing or not a string",
                    provider_name,
                )
            if not isinstance(name, str):
                raise APIFormatMismatchError(
                    "Custom API tool call 'function.name' is not a string",
                    provider_name,
                )
            if not isinstance(arguments, (str, dict)):
                raise APIFormatMismatchError(
                    "Custom API tool call arguments are not a string or object",
                    provider_name,
                )
        else:
            for value in (tool_id, name, arguments):
                if value is not None and not isinstance(value, str):
                    raise APIFormatMismatchError(
                        "Custom API tool call delta value is not a string",
                        provider_name,
                    )


def _validate_openai_shapes(data: Dict[str, Any], provider_name: str) -> None:
    """Validate the nested shapes the parser indexes into (#720, #754).

    Gateways occasionally emit ``choices`` as a list of strings, or
    ``message``/``usage`` as a scalar. The parser indexes into these
    (``choices[0].get(...)``, ``message.get(...)``, ``usage.get(...)``);
    validating at the parse boundary keeps the failure typed
    (``APIFormatMismatchError``) instead of leaking an ``AttributeError``
    that classification cannot read. Missing keys stay legal (optional
    fields); only present-but-wrong shapes are rejected -- including an
    explicit JSON ``null`` message/delta, which is not a missing key: the
    parser's ``.get(field, {})`` default only covers a MISSING key, so a
    null leaks ``AttributeError`` downstream (#754). ``choices`` and
    ``usage`` nulls stay legal: callers null-guard them with
    ``or []``/``or {}``.
    """
    choices = data.get("choices")
    if choices is not None and not isinstance(choices, list):
        raise APIFormatMismatchError(
            "Custom API 'choices' is not a list", provider_name,
        )
    for choice in choices or ():
        if not isinstance(choice, dict):
            raise APIFormatMismatchError(
                "Custom API choice is not an object", provider_name,
            )
        for field in ("message", "delta"):
            if field not in choice:
                continue  # missing key: legal optional field
            nested = choice[field]
            if not isinstance(nested, dict):
                # explicit null or wrong shape: .get(field, {}) would hand
                # the parser None and crash downstream (#754)
                raise APIFormatMismatchError(
                    f"Custom API choice {field} is not an object",
                    provider_name,
                )
            if "tool_calls" in nested:
                # both parsers iterate tool_calls directly; a scalar or a
                # non-object element/function crashes untyped (#754). The
                # message variant is a complete tool call (id/function.name/
                # function.arguments all subscripted); delta variants legally
                # omit those on streaming continuation chunks.
                _validate_tool_calls(
                    nested["tool_calls"],
                    provider_name,
                    require_complete=(field == "message"),
                )
    usage = data.get("usage")
    if usage is not None and not isinstance(usage, dict):
        raise APIFormatMismatchError(
            "Custom API usage is not an object", provider_name,
        )


class CustomConfig(ProviderConfig):
    """Configuration for custom OpenAI-compatible provider."""

    provider: Literal[ProviderType.CUSTOM] = ProviderType.CUSTOM

    @field_validator("api_key")
    @classmethod
    def validate_api_key(cls, v: str) -> str:
        """Custom providers may use empty API key for local endpoints."""
        return v  # Allow empty key


@ProviderRegistry.register(ProviderType.CUSTOM)
class CustomProvider(LLMProvider):
    """
    Custom OpenAI-compatible provider.

    Supports any OpenAI-compatible API endpoint:
    - vLLM (http://localhost:8000/v1)
    - Ollama (http://localhost:11434/v1)
    - LM Studio (http://localhost:1234/v1)
    - Any custom OpenAI-compatible endpoint
    """

    def __init__(self, config: CustomConfig):
        super().__init__(config)  # Initialize base class first
        self.base_url = None  # Custom attribute for base URL

        # Set base URL - should include /chat/completions for custom provider
        if config.base_url:
            self.base_url = config.base_url.rstrip("/")
        else:
            self.base_url = "http://localhost:1234/v1/chat/completions"

        logger.info(
            f"Initialized CustomProvider: {self.provider_name} ({self.base_url})"
        )

    async def initialize(self) -> None:
        """Initialize provider (no-op for custom providers)."""
        # No connection pool needed - we create new sessions per request
        pass

    def validate_config(self, config: ProviderConfig) -> None:
        """Validate custom provider configuration."""
        # Custom providers are flexible - just validate required fields
        if not config.model:
            raise ValueError("Custom provider requires 'model' to be specified")

    def _build_payload(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]],
        stream: bool,
    ) -> Dict[str, Any]:
        """Chat-completions request body, shared by the streaming and plain paths."""
        prepared_messages = strip_local_message_metadata(messages)
        for message in prepared_messages:
            content = message.get("content")
            if isinstance(content, (str, list)):
                message["content"] = (
                    tool_result_text(content) if message.get("role") == "tool"
                    else serialize_openai_chat_content(content, self.resolve_media)
                )
        # reasoning_content for models that take it back (DeepSeek V4, GLM,
        # Kimi); stored on the raw messages, which the strip above dropped.
        replay_reasoning_content(
            messages, prepared_messages, self.provider_type, self.model, bool(tools)
        )

        payload: Dict[str, Any] = {
            "model": self.config.model,
            "messages": prepared_messages,
            "stream": stream,
        }
        if stream:
            payload["stream_options"] = {"include_usage": True}

        if tools:
            # MCP returns {"name", "description", "parameters"}; OpenAI wants
            # {"type": "function", "function": {...same keys...}}.
            payload["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": tool.get("name"),
                        "description": tool.get("description", ""),
                        "parameters": tool.get("parameters", {}),
                    },
                }
                for tool in tools
            ]

        if self.config.max_tokens:
            payload["max_tokens"] = self.config.max_tokens

        # Sampling params (omitted for reasoning models that reject them) plus
        # opt-in reasoning effort, spelled reasoning_effort on OpenAI-compatible
        # endpoints. See providers/tuning.py.
        payload.update(sampling_params(self.config, self.model))
        payload.update(effort_params(self.config, EffortStyle.OPENAI))

        self.last_request_payload = payload
        return payload

    async def _make_request(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
        stream: bool = False,
    ) -> Dict[str, Any]:
        """Make HTTP request to custom API endpoint."""
        # Don't append /chat/completions if base_url already ends with it
        base = self.base_url or ""
        if base.rstrip("/").endswith("/chat/completions"):
            url = base.rstrip("/")
        else:
            url = f"{base.rstrip('/')}/chat/completions"

        headers = {
            "Content-Type": "application/json",
        }

        # Add API key if provided
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"

        payload = self._build_payload(messages, tools, stream)

        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    url,
                    headers=headers,
                    json=payload,
                    timeout=aiohttp.ClientTimeout(
                        total=self.config.timeout if self.config.timeout else None
                    ),
                ) as response:
                    if response.status != 200:
                        error_text = await response.text()
                        error = RuntimeError(
                            f"Custom API error {response.status}: {error_text}"
                        )
                        raise map_http_status_error(
                            error,
                            self.provider_name,
                            response.status,
                            response.headers,
                            error_code=_provider_error_code(error_text),
                            response_body=error_text,
                        ) from safe_goal_error_cause(error)

                    raw = await response.json()
                    if not isinstance(raw, dict):
                        # A bare string (or array) body is an endpoint that
                        # does not speak the OpenAI object protocol — typed
                        # at this boundary so classification never reads the
                        # rendered AttributeError text (#720).
                        raise APIFormatMismatchError(
                            "Custom API returned a non-object JSON body",
                            self.provider_name,
                        )
                    return dict(raw)
        except asyncio.TimeoutError as e:
            raise APITimeoutError(
                str(e),
                self.provider_name,
                error_code="timeout",
                original_error=e,
            ) from safe_goal_error_cause(e)
        except aiohttp.ClientError as e:
            raise APIConnectionError(
                str(e),
                self.provider_name,
                error_code="connection_error",
                original_error=e,
            ) from safe_goal_error_cause(e)

    async def call(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
        **kwargs: Any,
    ) -> UnifiedResponse:
        """Make non-streaming call to custom API."""
        logger.debug(f"CustomProvider.call (model={self.model})")

        response_data = await self._make_request(messages, tools, stream=False)
        # Validate the nested shapes the parser indexes into (choices
        # elements, message, usage) before the .get chain (#754): typed at
        # the parse boundary, not an AttributeError deep in parsing.
        _validate_openai_shapes(response_data, self.provider_name)

        # Parse response (OpenAI-compatible format). "choices" can be
        # present but EMPTY on empty/aborted responses from local servers,
        # proxies, or gateways — .get(..., [{}]) only covers a MISSING key,
        # not an empty list, so [0] can still IndexError (same failure class
        # as the trailing empty-choices SSE chunk in the streaming path).
        choices = response_data.get("choices") or []
        if not choices:
            raise EmptyResponseError(
                "Custom API returned no choices in response",
                self.provider_name,
                error_code="empty_response",
            )
        choice = choices[0]
        message = choice.get("message", {})

        # Parse content (some endpoints return "content": null)
        content_blocks = []
        if message.get("content"):
            content_blocks.append(TextContent(type="text", text=message["content"]))

        # Parse tool calls
        tool_uses = []
        if "tool_calls" in message:
            for tool_call in message["tool_calls"]:
                # OpenAI returns arguments as a JSON string, need to parse it
                arguments = tool_call["function"]["arguments"]
                if isinstance(arguments, str):
                    try:
                        arguments = json.loads(arguments)
                    except json.JSONDecodeError:
                        arguments = {}
                if not isinstance(arguments, dict):
                    # valid JSON that is not an object ("[1, 2]", "null") is no
                    # tool input: type it here, not as a ToolUseContent
                    # ValidationError (#754)
                    raise APIFormatMismatchError(
                        "Custom API tool call arguments are not a JSON object",
                        self.provider_name,
                    )
                tool_uses.append(
                    ToolUseContent(
                        type="tool_use",
                        id=tool_call["id"],
                        name=tool_call["function"]["name"],
                        input=arguments,
                    )
                )

        # A choice with neither text nor tool calls is an empty response
        # (e.g. "content": null). UnifiedResponse rejects zero content blocks
        # with an opaque ValidationError, so surface it as a clean error.
        if not content_blocks and not tool_uses:
            raise EmptyResponseError(
                "Custom API returned a choice with no content or tool calls",
                self.provider_name,
                error_code="empty_response",
            )

        # Parse usage (OpenAI, Azure, z.ai, xAI, Kimi, DeepSeek cache fields)
        usage_info = response_data.get("usage") or {}
        cache_read, cache_creation = _openai_cache_tokens(usage_info)
        usage = UsageInfo(
            prompt_tokens=usage_info.get("prompt_tokens", 0) or 0,
            completion_tokens=usage_info.get("completion_tokens", 0) or 0,
            prompt_tokens_known=usage_info.get("prompt_tokens") is not None,
            completion_tokens_known=usage_info.get("completion_tokens") is not None,
            total_tokens=usage_info.get("total_tokens", 0),
            cache_read_tokens=cache_read,
            cache_creation_tokens=cache_creation,
        )

        return UnifiedResponse(
            content=list(content_blocks + tool_uses),  # type: ignore[operator]
            usage=usage,
            finish_reason=choice.get("finish_reason", "stop"),
            model=self.model,
            provider=self.provider_type,
            provider_reasoning=chat_provider_reasoning(
                self.provider_type, self.model, message.get("reasoning_content")
            ),
        )

    async def stream(  # type: ignore[override]
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
        **kwargs: Any,
    ) -> AsyncIterator[StreamingResponse]:
        """Stream response from custom API with unified transport errors."""
        try:
            async for response in self._stream_impl(messages, tools, **kwargs):
                yield response
        except asyncio.TimeoutError as e:
            raise APITimeoutError(
                str(e),
                self.provider_name,
                error_code="timeout",
                original_error=e,
            ) from safe_goal_error_cause(e)
        except aiohttp.ClientError as e:
            raise APIConnectionError(
                str(e),
                self.provider_name,
                error_code="connection_error",
                original_error=e,
            ) from safe_goal_error_cause(e)

    async def _stream_impl(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
        **kwargs: Any,
    ) -> AsyncIterator[StreamingResponse]:
        """Stream response from custom API."""
        logger.debug(f"CustomProvider.stream (model={self.model})")

        # Don't append /chat/completions if base_url already ends with it
        base = self.base_url or ""
        if base.rstrip("/").endswith("/chat/completions"):
            url = base.rstrip("/")
        else:
            url = f"{base.rstrip('/')}/chat/completions"

        headers = {
            "Content-Type": "application/json",
        }

        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"

        payload = self._build_payload(messages, tools, True)
        logger.debug(f"Custom provider stream: POST {url} model={self.config.model}")

        async with aiohttp.ClientSession() as session:
            async with session.post(
                url,
                headers=headers,
                json=payload,
                timeout=aiohttp.ClientTimeout(
                    total=self.config.timeout if self.config.timeout else None
                ),
            ) as response:
                if response.status != 200:
                    error_text = await response.text()
                    error = RuntimeError(
                        f"Custom API error {response.status}: {error_text}"
                    )
                    raise map_http_status_error(
                        error,
                        self.provider_name,
                        response.status,
                        response.headers,
                        error_code=_provider_error_code(error_text),
                        response_body=error_text,
                    ) from safe_goal_error_cause(error)

                # Parse SSE stream
                usage_info = None
                finish_reason = None
                reasoning_parts: List[str] = []
                has_output = False

                async for line in response.content:
                    line_str = line.decode("utf-8").strip()

                    if not line_str or line_str == "data: [DONE]":
                        continue

                    if line_str.startswith("data: "):
                        data_str = line_str[6:]

                        try:
                            data = json.loads(data_str)
                        except json.JSONDecodeError:
                            continue
                        data = _coerce_sse_object(data, self.provider_name)

                        # Parse chunk. "choices" can be present but EMPTY on a
                        # trailing usage-only chunk (we request stream_options
                        # include_usage above) or on an empty/partial response
                        # from a timed-out local server — .get(..., [{}]) only
                        # covers a MISSING key, not an empty list, so [0] can
                        # still IndexError.
                        choices = data.get("choices") or [{}]
                        delta = choices[0].get("delta", {})

                        # Thinking models (DeepSeek, GLM, Kimi) stream it apart
                        # from the answer; kept to send back on the next request.
                        if delta.get("reasoning_content"):
                            reasoning_parts.append(delta["reasoning_content"])

                        # Text content
                        if "content" in delta and delta["content"]:
                            has_output = True
                            yield StreamingResponse(
                                delta=TextDelta(content=delta["content"])
                            )

                        # Tool call delta
                        if "tool_calls" in delta:
                            has_output = has_output or bool(delta["tool_calls"])
                            for tool_delta in delta["tool_calls"]:
                                yield StreamingResponse(
                                    delta=ToolCallDelta(
                                        tool_call_id=tool_delta.get("id"),
                                        tool_name=tool_delta.get("function", {}).get(
                                            "name"
                                        ),
                                        tool_arguments_delta=tool_delta.get(
                                            "function", {}
                                        ).get("arguments"),
                                    )
                                )

                        # Usage info (final chunk)
                        if "usage" in data:
                            usage = data["usage"] or {}
                            cache_read, cache_creation = _openai_cache_tokens(usage)
                            usage_info = UsageInfo(
                                prompt_tokens=usage.get("prompt_tokens", 0) or 0,
                                completion_tokens=usage.get("completion_tokens", 0) or 0,
                                prompt_tokens_known=usage.get("prompt_tokens") is not None,
                                completion_tokens_known=usage.get("completion_tokens") is not None,
                                total_tokens=usage.get("total_tokens", 0),
                                cache_read_tokens=cache_read,
                                cache_creation_tokens=cache_creation,
                            )

                        # Finish reason: keep the last one seen. The trailing
                        # usage-only chunk carries none and must not erase the
                        # "length" reported by the chunk before it.
                        finish_reason = choices[0].get("finish_reason") or finish_reason

                if not has_output:
                    message = "Custom API returned an empty streaming response"
                    ollama_endpoint = False
                    try:
                        ollama_endpoint = urlsplit(base).port == 11434
                    except ValueError:
                        pass
                    safe_message = None
                    if ollama_endpoint:
                        message += (
                            ". For Ollama, increase OLLAMA_CONTEXT_LENGTH or the "
                            "model's num_ctx setting so the prompt fits"
                        )
                        safe_message = (
                            "Custom endpoint returned an empty response. If this is "
                            "Ollama, increase OLLAMA_CONTEXT_LENGTH or set the "
                            "model's num_ctx setting so the prompt fits."
                        )
                    raise EmptyResponseError(
                        message,
                        self.provider_name,
                        error_code="empty_response",
                        safe_message=safe_message,
                    )

                # Yield the final chunk. A server that omits usage still owes
                # the caller its finish_reason (auto-continue keys off "length").
                if usage_info or finish_reason:
                    yield StreamingResponse(
                        delta=TextDelta(content=""),
                        usage=usage_info,
                        is_final=True,
                        finish_reason=finish_reason,
                        raw_chunk={"finish_reason": finish_reason},
                        provider_reasoning=chat_provider_reasoning(
                            self.provider_type, self.model, "".join(reasoning_parts)
                        ),
                    )
