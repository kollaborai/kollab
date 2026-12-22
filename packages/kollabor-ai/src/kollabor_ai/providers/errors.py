"""
Unified error hierarchy for LLM provider exceptions.

Provides standardized error types for OpenAI, Anthropic, and Azure OpenAI providers.
Maps provider-specific exceptions to unified error types with safe user messages.
"""

import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from math import isfinite
from typing import Any, Dict, Mapping, Optional

from ..goal_image_scope import goal_image_diagnostics_active, safe_goal_error_cause
from ..message_content import redact_error_media, safe_provider_error_code
from .security import LoggingRedactor


class ProviderError(Exception):
    """
    Base exception for all provider errors.

    Stores error context including provider name, error code, and original exception.
    Provides safe user-facing messages that don't leak sensitive data.

    Attributes:
        message: Original error message (may contain sensitive data)
        provider: Provider name (openai, anthropic, azure_openai)
        error_code: Machine-readable error code
        original_error: Original exception that caused this error
        safe_message: User-safe message (no API keys, tokens, etc.)
    """

    def __init__(
        self,
        message: str,
        provider: str,
        error_code: Optional[str] = None,
        original_error: Optional[Exception] = None,
        safe_message: Optional[str] = None,
    ):
        """
        Initialize provider error.

        Args:
            message: Original error message (may contain sensitive data)
            provider: Provider name
            error_code: Machine-readable error code
            original_error: Original exception
            safe_message: User-safe message (defaults to sanitized message)
        """
        raw_message = str(message)
        if goal_image_diagnostics_active() and any(
            phrase in raw_message.lower()
            for phrase in (
                "context window", "context_window", "context_length",
                "maximum context length", "too many tokens", "prompt is too long",
            )
        ):
            error_code = "context_window_exceeded"
        message = LoggingRedactor.redact(redact_error_media(raw_message))
        safe_message = (
            LoggingRedactor.redact(redact_error_media(str(safe_message)))
            if safe_message else safe_message
        )
        super().__init__(message)
        self.message = message
        self.provider = provider
        self.error_code = safe_provider_error_code(error_code)
        self.original_error = safe_goal_error_cause(original_error)
        self.safe_message = safe_message or self._sanitize_message(message)

    def _sanitize_message(self, message: str) -> str:
        """
        Sanitize error message to remove sensitive data.

        Removes API keys, bearer tokens, and authorization headers.

        Args:
            message: Original error message

        Returns:
            Sanitized message safe for user display
        """
        # Remove Anthropic API keys first (sk-ant-*, must come before sk-*)
        message = re.sub(r"sk-ant-[a-zA-Z0-9\-_]{20,}", "sk-ant-****", message)

        # Remove OpenAI project keys (sk-proj-*, must come before sk-*)
        message = re.sub(r"sk-proj-[a-zA-Z0-9\-_]{20,}", "sk-proj-****", message)

        # Remove OpenAI API keys (sk-*)
        message = re.sub(r"sk-[a-zA-Z0-9\-_]{20,}", "sk-****", message)

        # Remove bearer tokens (before Authorization header)
        message = re.sub(
            r"Bearer\s+[a-zA-Z0-9\-._~+/]+=*", "Bearer [REDACTED]", message
        )

        # Remove authorization headers, including optional Basic/Bearer schemes.
        message = re.sub(
            r"Authorization:\s*(?:(?:Bearer|Basic)\s+)?[^\s,;]+",
            "Authorization: [REDACTED]",
            message,
            flags=re.IGNORECASE,
        )

        # Remove provider-specific API key headers.
        message = re.sub(
            r"\b(x-goog-api-key|x-api-key|api-key)\s*:\s*[^\s,;]+",
            r"\1: [REDACTED]",
            message,
            flags=re.IGNORECASE,
        )

        # Remove query credentials while preserving surrounding URL context.
        message = re.sub(
            r"([?&](?:api[_-]?key|key|access[_-]?token|refresh[_-]?token|"
            r"client[_-]?secret|token|credentials?)=)[^&#\s]+",
            r"\1[REDACTED]",
            message,
            flags=re.IGNORECASE,
        )

        return message

    def to_dict(self) -> Dict[str, Any]:
        """
        Serialize error to dictionary.

        Returns:
            Dictionary with error context (only safe data)
        """
        return {
            "error_type": self.__class__.__name__,
            "provider": self.provider,
            "error_code": self.error_code,
            "safe_message": self.safe_message,
        }

    def __str__(self) -> str:
        """
        Return safe string representation.

        Returns:
            Safe message (never leaks sensitive data)
        """
        return self.safe_message


class AuthenticationError(ProviderError):
    """
    Authentication failed (invalid API key, token, or credentials).

    Safe message: "Invalid API key. Please check your API key."
    """

    def __init__(
        self,
        message: str,
        provider: str,
        error_code: Optional[str] = None,
        original_error: Optional[Exception] = None,
        safe_message: Optional[str] = None,
    ):
        """
        Initialize authentication error.

        Args:
            message: Original error message
            provider: Provider name
            error_code: Machine-readable error code
            original_error: Original exception
            safe_message: Optional custom safe message
        """
        if safe_message is None:
            safe_message = f"Invalid {provider} API key. Please check your API key."
        super().__init__(message, provider, error_code, original_error, safe_message)


class RateLimitError(ProviderError):
    """
    Rate limit exceeded (too many requests).

    Stores retry_after duration if available in response headers.

    Attributes:
        retry_after: Seconds to wait before retrying (optional)
    """

    def __init__(
        self,
        message: str,
        provider: str,
        retry_after: Optional[float] = None,
        error_code: Optional[str] = None,
        original_error: Optional[Exception] = None,
        safe_message: Optional[str] = None,
    ):
        """
        Initialize rate limit error.

        Args:
            message: Original error message
            provider: Provider name
            retry_after: Seconds to wait before retrying
            error_code: Machine-readable error code
            original_error: Original exception
            safe_message: Optional custom safe message
        """
        self.retry_after = retry_after

        if safe_message is None:
            if retry_after is not None:
                safe_message = f"Rate limit exceeded. Retry after {retry_after}s."
            else:
                safe_message = "Rate limit exceeded. Please try again later."

        super().__init__(message, provider, error_code, original_error, safe_message)

    def to_dict(self) -> Dict[str, Any]:
        """
        Serialize error to dictionary.

        Returns:
            Dictionary with error context including retry_after
        """
        data = super().to_dict()
        if self.retry_after is not None:
            data["retry_after"] = self.retry_after
        return data


class InvalidRequestError(ProviderError):
    """
    Invalid request (malformed request, invalid parameters, etc.).

    Safe message: "Invalid request. Check your request parameters."
    """

    def __init__(
        self,
        message: str,
        provider: str,
        error_code: Optional[str] = None,
        original_error: Optional[Exception] = None,
        safe_message: Optional[str] = None,
    ):
        """
        Initialize invalid request error.

        Args:
            message: Original error message
            provider: Provider name
            error_code: Machine-readable error code
            original_error: Original exception
            safe_message: Optional custom safe message
        """
        if safe_message is None:
            safe_message = (
                self._sanitize_message(message)
                if message
                else "Invalid request. Check your request parameters."
            )
        super().__init__(message, provider, error_code, original_error, safe_message)


class ContextLengthExceededError(InvalidRequestError):
    """
    Message exceeds model's context length.

    Subclass of InvalidRequestError for specific handling.

    Safe message: "Message exceeds model's context length. Please reduce message size."
    """

    def __init__(
        self,
        message: str,
        provider: str,
        error_code: Optional[str] = None,
        original_error: Optional[Exception] = None,
        safe_message: Optional[str] = None,
    ):
        """
        Initialize context length exceeded error.

        Args:
            message: Original error message
            provider: Provider name
            error_code: Machine-readable error code
            original_error: Original exception
            safe_message: Optional custom safe message
        """
        if safe_message is None:
            safe_message = (
                "Message exceeds model's context length. Please reduce message size."
            )
        super().__init__(message, provider, error_code, original_error, safe_message)


class APITimeoutError(ProviderError):
    """
    API request timed out.

    Safe message: "Request timed out. Please try again."
    """

    def __init__(
        self,
        message: str,
        provider: str,
        error_code: Optional[str] = None,
        original_error: Optional[Exception] = None,
        safe_message: Optional[str] = None,
        retry_after: Optional[float] = None,
    ):
        """
        Initialize timeout error.

        Args:
            message: Original error message
            provider: Provider name
            error_code: Machine-readable error code
            original_error: Original exception
            safe_message: Optional custom safe message
        """
        self.retry_after = retry_after
        if safe_message is None:
            safe_message = "Request timed out. Please try again."
        super().__init__(message, provider, error_code, original_error, safe_message)

    def to_dict(self) -> Dict[str, Any]:
        data = super().to_dict()
        if self.retry_after is not None:
            data["retry_after"] = self.retry_after
        return data


class APIConnectionError(ProviderError):
    """
    Connection failed (network error, DNS failure, etc.).

    Safe message: "Connection failed. Please check your network."
    """

    def __init__(
        self,
        message: str,
        provider: str,
        error_code: Optional[str] = None,
        original_error: Optional[Exception] = None,
        safe_message: Optional[str] = None,
    ):
        """
        Initialize connection error.

        Args:
            message: Original error message
            provider: Provider name
            error_code: Machine-readable error code
            original_error: Original exception
            safe_message: Optional custom safe message
        """
        if safe_message is None:
            safe_message = "Connection failed. Please check your network."
        super().__init__(message, provider, error_code, original_error, safe_message)


class ServerError(ProviderError):
    """
    Provider server error (5xx status codes).

    Attributes:
        status_code: HTTP status code (500-599)
    """

    def __init__(
        self,
        message: str,
        provider: str,
        status_code: int,
        error_code: Optional[str] = None,
        original_error: Optional[Exception] = None,
        safe_message: Optional[str] = None,
        retry_after: Optional[float] = None,
    ):
        """
        Initialize server error.

        Args:
            message: Original error message
            provider: Provider name
            status_code: HTTP status code (500-599)
            error_code: Machine-readable error code
            original_error: Original exception
            safe_message: Optional custom safe message
        """
        self.status_code = status_code
        self.retry_after = retry_after
        if safe_message is None:
            safe_message = f"{provider.capitalize()} server error ({status_code}). Please try again later."
        super().__init__(message, provider, error_code, original_error, safe_message)

    def to_dict(self) -> Dict[str, Any]:
        """
        Serialize error to dictionary.

        Returns:
            Dictionary with error context including status_code
        """
        data = super().to_dict()
        data["status_code"] = self.status_code
        if self.retry_after is not None:
            data["retry_after"] = self.retry_after
        return data


class TransientHTTPError(ProviderError):
    """A retryable HTTP status outside the timeout and 5xx error classes."""

    def __init__(
        self,
        message: str,
        provider: str,
        status_code: int,
        error_code: Optional[str] = None,
        original_error: Optional[Exception] = None,
        safe_message: Optional[str] = None,
        retry_after: Optional[float] = None,
    ):
        self.status_code = status_code
        self.retry_after = retry_after
        if safe_message is None:
            safe_message = (
                f"{provider.capitalize()} temporarily unavailable ({status_code}). "
                "Please try again later."
            )
        super().__init__(message, provider, error_code, original_error, safe_message)

    def to_dict(self) -> Dict[str, Any]:
        data = super().to_dict()
        data["status_code"] = self.status_code
        if self.retry_after is not None:
            data["retry_after"] = self.retry_after
        return data


class EmptyResponseError(ProviderError):
    """Provider returned no content, tool calls, usage, or raw chunks."""

    def __init__(
        self,
        message: str,
        provider: str,
        error_code: Optional[str] = None,
        original_error: Optional[Exception] = None,
        safe_message: Optional[str] = None,
    ):
        if safe_message is None:
            safe_message = (
                f"{provider.capitalize()} returned an empty response. "
                "Please try again."
            )
        super().__init__(message, provider, error_code, original_error, safe_message)


class APIFormatMismatchError(ProviderError):
    """Provider payload is not the expected object shape.

    Raised at a parse boundary when an endpoint returns a bare string or
    another non-object payload where the protocol requires an object
    (#720): the queue previously detected this by matching the rendered
    AttributeError text. The typed error carries
    ``error_code="api_format_mismatch"`` so classification reads the type,
    never the message.
    """

    def __init__(
        self,
        message: str,
        provider: str,
        original_error: Optional[Exception] = None,
    ):
        super().__init__(
            message, provider, "api_format_mismatch", original_error,
        )


def parse_retry_after(
    value: Any,
    *,
    now: Optional[datetime] = None,
) -> Optional[float]:
    """Parse Retry-After delta-seconds or HTTP-date without raising."""
    if value is None:
        return None

    raw_value = str(value).strip()
    if not raw_value:
        return None

    try:
        seconds = float(raw_value)
        if isfinite(seconds) and seconds >= 0:
            return seconds
    except (TypeError, ValueError):
        pass

    try:
        retry_at = parsedate_to_datetime(raw_value)
        if retry_at.tzinfo is None:
            retry_at = retry_at.replace(tzinfo=timezone.utc)
        current_time = now or datetime.now(timezone.utc)
        return max(0.0, (retry_at - current_time).total_seconds())
    except (TypeError, ValueError, OverflowError):
        return None


def parse_retry_after_headers(
    headers: Optional[Mapping[str, Any]] = None,
    *,
    now: Optional[datetime] = None,
) -> Optional[float]:
    """Parse provider retry headers, preferring millisecond precision."""
    if not headers:
        return None

    def get_header(name: str) -> Any:
        value = headers.get(name)
        if value is not None:
            return value
        for key, candidate in headers.items():
            if str(key).lower() == name:
                return candidate
        return None

    raw_milliseconds = get_header("retry-after-ms")
    if raw_milliseconds is not None:
        try:
            milliseconds = float(str(raw_milliseconds).strip())
            if isfinite(milliseconds) and milliseconds >= 0:
                return milliseconds / 1000.0
        except (TypeError, ValueError):
            pass

    return parse_retry_after(get_header("retry-after"), now=now)


@dataclass(frozen=True)
class StructuredErrorInfo:
    """Machine-readable error classification, derived from type and code only.

    Rendering an error message is a lossy one-way transform: provider names get
    prefixed in, login hints get appended, media gets redacted. Classification
    that reads that text cannot survive it (#549, #720). Everything downstream
    of the provider boundary classifies through this snapshot instead.
    """

    error_class: str
    error_code: Optional[str] = None
    provider: Optional[str] = None
    retryable: bool = False
    retry_after: Optional[float] = None
    cause: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        data: Dict[str, Any] = {
            "error_class": self.error_class,
            "error_code": self.error_code,
            "retryable": self.retryable,
        }
        if self.provider:
            data["provider"] = self.provider
        if self.retry_after is not None:
            data["retry_after"] = self.retry_after
        if self.cause:
            data["cause"] = self.cause
        return data


CONTEXT_OVERFLOW_CODES = frozenset(
    {
        "model_context_window_exceeded",
        "context_window_exceeded",
        "context_length_exceeded",
    }
)

_RETRYABLE_TRANSPORT_CODES = frozenset({"connection_error", "timeout"})


def is_context_overflow(info: StructuredErrorInfo) -> bool:
    """True for a structured classification that names a context overflow."""
    return info.error_class == "context_length" or (
        info.error_code is not None and info.error_code in CONTEXT_OVERFLOW_CODES
    )


def structured_error_info(exc: BaseException) -> StructuredErrorInfo:
    """Classify an exception primarily from its type and typed attributes.

    Typed classification comes first: the exception's class plus its typed
    attributes (``error_code``, ``status_code``, ``code``, ``provider``,
    ``retry_after``). For exceptions that carry no type, code, or status —
    and only there — main's canonical bounded text markers for the
    transient classes (``429``, ``5xx``, ``Network error``) decide, keeping
    retry behavior identical to main's taxonomy (main is canonical; #549
    teaches that arbitrary rendered text is never classification signal).
    """

    error_code = getattr(exc, "error_code", None)
    if not error_code:
        error_code = getattr(exc, "code", None)
    nested = getattr(exc, "error", None)
    if not error_code and isinstance(nested, dict):
        error_code = nested.get("code")
    if isinstance(error_code, str):
        error_code = safe_provider_error_code(error_code) or None
    else:
        error_code = None
    provider = getattr(exc, "provider", None)
    original = getattr(exc, "original_error", None)
    cause = type(original).__name__ if isinstance(original, BaseException) else None
    retry_after = getattr(exc, "retry_after", None)
    status = getattr(exc, "status_code", None)
    transport_by_code = error_code in _RETRYABLE_TRANSPORT_CODES
    server_by_code = isinstance(error_code, str) and error_code.startswith(
        "server_error"
    )
    rate_by_status = status == 429
    server_by_status = isinstance(status, int) and 500 <= status < 600
    transient_by_status = status in (408, 409)

    if isinstance(exc, AuthenticationError):
        return StructuredErrorInfo(
            "authentication", error_code or "authentication_error", provider,
            retryable=False, cause=cause,
        )
    if isinstance(exc, RateLimitError):
        return StructuredErrorInfo(
            "rate_limit", error_code or "rate_limit_error", provider,
            retryable=error_code != "insufficient_quota",
            retry_after=retry_after, cause=cause,
        )
    if isinstance(exc, ContextLengthExceededError):
        return StructuredErrorInfo(
            "context_length", error_code or "context_length_exceeded", provider,
            retryable=False, cause=cause,
        )
    if isinstance(exc, InvalidRequestError):
        return StructuredErrorInfo(
            "invalid_request", error_code or "invalid_request", provider,
            retryable=False, cause=cause,
        )
    if isinstance(exc, EmptyResponseError):
        return StructuredErrorInfo(
            "empty_response", error_code, provider, retryable=True, cause=cause,
        )
    if isinstance(exc, APIFormatMismatchError):
        return StructuredErrorInfo(
            "api_format_mismatch", error_code or "api_format_mismatch", provider,
            retryable=False, cause=cause,
        )
    if isinstance(exc, APITimeoutError):
        return StructuredErrorInfo(
            "timeout", error_code or "timeout", provider,
            retryable=True, retry_after=retry_after, cause=cause,
        )
    if isinstance(exc, APIConnectionError):
        return StructuredErrorInfo(
            "connection", error_code or "connection_error", provider,
            retryable=True, retry_after=retry_after, cause=cause,
        )
    if isinstance(exc, ServerError):
        return StructuredErrorInfo(
            "server", error_code, provider,
            retryable=True, retry_after=retry_after, cause=cause,
        )
    if isinstance(exc, TransientHTTPError):
        return StructuredErrorInfo(
            "transient_http", error_code, provider,
            retryable=True, retry_after=retry_after, cause=cause,
        )
    if isinstance(exc, ProviderError):
        # A base-class error carries only what its mapper set. Classify by
        # typed attributes; an unmapped status or code is not retryable.
        if rate_by_status:
            return StructuredErrorInfo(
                "rate_limit", error_code or "rate_limit_error", provider,
                retryable=True, retry_after=retry_after, cause=cause,
            )
        if server_by_status or server_by_code or transport_by_code:
            error_class = "server" if (server_by_status or server_by_code) else "transport"
            return StructuredErrorInfo(
                error_class, error_code, provider,
                retryable=True, retry_after=retry_after, cause=cause,
            )
        if transient_by_status:
            return StructuredErrorInfo(
                "transient_http", error_code, provider,
                retryable=True, retry_after=retry_after, cause=cause,
            )
        return StructuredErrorInfo(
            "provider", error_code, provider, retryable=False, cause=cause,
        )

    # Untyped exception: typed attributes first; then, and only then, main's
    # canonical bounded text markers for the transient classes main still
    # recognizes on untyped failures (rate \b429\b, server \b5\d{2}\b /
    # "Network error"). Timeout and connection have no text fallback here —
    # main classifies them from typed classes and codes alone.
    if rate_by_status:
        return StructuredErrorInfo(
            "rate_limit", error_code, provider,
            retryable=True, retry_after=retry_after, cause=cause,
        )
    if server_by_status or server_by_code or transport_by_code:
        error_class = "server" if (server_by_status or server_by_code) else "transport"
        return StructuredErrorInfo(
            error_class, error_code, provider,
            retryable=True, retry_after=retry_after, cause=cause,
        )
    if transient_by_status:
        return StructuredErrorInfo(
            "transient_http", error_code, provider,
            retryable=True, retry_after=retry_after, cause=cause,
        )
    text = str(exc)
    if re.search(r"\b429\b", text):
        return StructuredErrorInfo(
            "rate_limit", error_code, provider,
            retryable=True, retry_after=retry_after, cause=cause,
        )
    if re.search(r"\b5\d{2}\b", text) or "Network error" in text:
        return StructuredErrorInfo(
            "server", error_code, provider,
            retryable=True, retry_after=retry_after, cause=cause,
        )
    return StructuredErrorInfo(
        type(exc).__name__, error_code, provider, retryable=False, cause=cause,
    )


def map_http_status_error(
    error: Exception,
    provider: str,
    status_code: int,
    headers: Optional[Mapping[str, Any]] = None,
    *,
    authentication_safe_message: Optional[str] = None,
    not_found_safe_message: Optional[str] = None,
    detail: str = "",
    error_code: Optional[str] = None,
    response_body: Any = None,
) -> ProviderError:
    """Map an HTTP status while preserving response headers for retry policy.

    ``detail`` is the provider's own explanation from the response body. It is
    appended to the message so the error says what was actually wrong, and so
    the body-text checks below (context length) can match on real content
    instead of on httpx's generic status line.
    """
    error_message = str(error)
    if detail:
        error_message = f"{error_message}: {detail}"
    response_headers = headers or {}
    retry_after = parse_retry_after_headers(response_headers)
    provider_error_code = provider_error_code_from_body(response_body)

    if status_code == 401:
        return AuthenticationError(
            error_message,
            provider,
            error_code="authentication_error",
            original_error=error,
            safe_message=authentication_safe_message,
        )

    if status_code == 429:
        return RateLimitError(
            error_message,
            provider,
            retry_after=retry_after,
            error_code=(
                safe_provider_error_code(error_code)
                or provider_error_code
                or "rate_limit_error"
            ),
            original_error=error,
        )

    if status_code == 408:
        return APITimeoutError(
            error_message,
            provider,
            error_code="timeout",
            original_error=error,
            retry_after=retry_after,
        )

    if status_code == 409:
        return TransientHTTPError(
            error_message,
            provider,
            status_code=status_code,
            error_code="transient_http_409",
            original_error=error,
            retry_after=retry_after,
        )

    if status_code == 400:
        if (
            "context_length" in error_message.lower()
            or "max_tokens" in error_message.lower()
        ):
            return ContextLengthExceededError(
                error_message,
                provider,
                error_code="context_length_exceeded",
                original_error=error,
            )
        return InvalidRequestError(
            error_message,
            provider,
            error_code="invalid_request",
            original_error=error,
        )

    if status_code == 404:
        return InvalidRequestError(
            error_message,
            provider,
            error_code="not_found",
            original_error=error,
            safe_message=not_found_safe_message,
        )

    if 500 <= status_code < 600:
        return ServerError(
            error_message,
            provider,
            status_code=status_code,
            error_code=f"server_error_{status_code}",
            original_error=error,
            retry_after=retry_after,
        )

    return ProviderError(
        error_message,
        provider,
        error_code=f"http_error_{status_code}",
        original_error=error,
    )


def provider_error_code_from_body(body: Any) -> Optional[str]:
    """Return a provider's safe machine code from a decoded or raw error body."""
    if isinstance(body, str):
        try:
            body = json.loads(body)
        except (TypeError, ValueError):
            return None
    if not isinstance(body, Mapping):
        return None
    error = body.get("error")
    if not isinstance(error, Mapping):
        return None
    code = error.get("code")
    return safe_provider_error_code(code)


def map_httpx_error(
    error: Exception,
    provider: str,
    *,
    authentication_safe_message: Optional[str] = None,
    not_found_safe_message: Optional[str] = None,
) -> ProviderError:
    """Map httpx transport/status failures to the shared provider hierarchy."""
    try:
        import httpx
    except ImportError:
        return ProviderError(str(error), provider, original_error=error)

    error_message = str(error)
    if isinstance(error, httpx.TimeoutException):
        return APITimeoutError(
            error_message,
            provider,
            error_code="timeout",
            original_error=error,
        )

    if isinstance(error, httpx.TransportError):
        return APIConnectionError(
            error_message,
            provider,
            error_code="connection_error",
            original_error=error,
        )

    if isinstance(error, httpx.HTTPStatusError):
        response = error.response
        try:
            response_body = response.json()
        except Exception:  # noqa: BLE001 -- not every provider returns JSON
            response_body = None
        return map_http_status_error(
            error,
            provider,
            response.status_code,
            response.headers,
            authentication_safe_message=authentication_safe_message,
            not_found_safe_message=not_found_safe_message,
            detail=_response_detail(response),
            error_code=_response_error_code(response),
            response_body=response_body,
        )

    return ProviderError(error_message, provider, original_error=error)


def _response_detail(response: Any) -> str:
    """Provider-supplied explanation from an error response body.

    ``str(httpx.HTTPStatusError)`` is only ``"Client error '400 Bad Request'
    for url ..."`` -- it never says *why*. Every provider states the actual
    reason in the response body (Google's ``error.message``, OpenAI's
    ``error.message``, plain text elsewhere), and discarding it turns every
    4xx into an unactionable status line. Messages are redacted downstream by
    ``ProviderError._sanitize_message``.
    """
    try:
        body = response.json()
    except Exception:  # noqa: BLE001 -- not JSON, fall back to text
        try:
            text = (response.text or "").strip()
        except Exception:  # noqa: BLE001
            return ""
        return text[:500]

    if isinstance(body, dict):
        error = body.get("error")
        if isinstance(error, dict):
            message = error.get("message") or error.get("status") or ""
            if message:
                return str(message)[:500]
        if isinstance(error, str) and error:
            return error[:500]
        for key in ("message", "detail", "error_description"):
            value = body.get(key)
            if isinstance(value, str) and value:
                return value[:500]
    return str(body)[:500] if body else ""


def _response_error_code(response: Any) -> Optional[str]:
    """Read the structured provider code without relying on rendered text."""
    try:
        body = response.json()
    except Exception:  # noqa: BLE001 -- non-JSON response
        return None
    if not isinstance(body, dict):
        return None
    error = body.get("error")
    if not isinstance(error, dict):
        return None
    code = error.get("code")
    return code if isinstance(code, str) else None


def map_openai_error(error: Exception, provider: str = "openai") -> ProviderError:
    """
    Map OpenAI API exceptions to unified error types.

    Handles OpenAI SDK exceptions, httpx errors, and generic exceptions.

    Args:
        error: Original exception from OpenAI SDK
        provider: Provider name (default: "openai")

    Returns:
        Mapped ProviderError subclass
    """
    error_message = str(error)

    # Import OpenAI SDK exceptions
    try:
        from openai import APIConnectionError as OpenAIConnectionError
        from openai import APIStatusError
        from openai import APITimeoutError as OpenAITimeoutError
        from openai import AuthenticationError as OpenAIAuthError
        from openai import BadRequestError as OpenAIBadRequestError
        from openai import NotFoundError as OpenAINotFoundError
        from openai import RateLimitError as OpenAIRateLimitError
    except ImportError:
        # SDK not installed, fall back to generic handling
        OpenAIAuthError = None  # type: ignore[assignment,misc]
        OpenAIRateLimitError = None  # type: ignore[assignment,misc]
        OpenAIBadRequestError = None  # type: ignore[assignment,misc]
        OpenAINotFoundError = None  # type: ignore[assignment,misc]
        APIStatusError = None  # type: ignore[assignment,misc]
        OpenAITimeoutError = None  # type: ignore[assignment,misc]
        OpenAIConnectionError = None  # type: ignore[assignment,misc]

    # OpenAI SDK errors
    if OpenAIAuthError is not None and isinstance(error, OpenAIAuthError):
        return AuthenticationError(
            error_message,
            provider,
            error_code="authentication_error",
            original_error=error,
        )

    if OpenAIRateLimitError is not None and isinstance(error, OpenAIRateLimitError):
        # Extract retry-after from response headers if available
        response = getattr(error, "response", None)
        retry_after = None
        error_code = None
        if response is not None:
            headers = getattr(response, "headers", {})
            retry_after = parse_retry_after_headers(headers)
            error_code = _response_error_code(response)
        response_body = getattr(error, "body", None)
        if response_body is None and getattr(error, "response", None) is not None:
            try:
                response_body = error.response.json()
            except Exception:  # noqa: BLE001 -- SDK response may not be JSON
                pass

        return RateLimitError(
            error_message,
            provider,
            retry_after=retry_after,
            error_code=(
                safe_provider_error_code(error_code)
                or provider_error_code_from_body(response_body)
                or "rate_limit_error"
            ),
            original_error=error,
        )

    if OpenAIBadRequestError is not None and isinstance(error, OpenAIBadRequestError):
        # Check for context length exceeded
        if (
            "context_length" in error_message.lower()
            or "max_tokens" in error_message.lower()
        ):
            return ContextLengthExceededError(
                error_message,
                provider,
                error_code="context_length_exceeded",
                original_error=error,
            )

        return InvalidRequestError(
            error_message,
            provider,
            error_code="invalid_request",
            original_error=error,
        )

    if OpenAINotFoundError is not None and isinstance(error, OpenAINotFoundError):
        return InvalidRequestError(
            error_message,
            provider,
            error_code="not_found",
            original_error=error,
        )

    if APIStatusError is not None and isinstance(error, APIStatusError):
        status_code = getattr(error, "status_code", None)
        if status_code is not None:
            response = getattr(error, "response", None)
            headers = getattr(response, "headers", {}) if response is not None else {}
            try:
                response_body = response.json() if response is not None else None
            except Exception:  # noqa: BLE001 -- SDK response may not be JSON
                response_body = None
            return map_http_status_error(
                error,
                provider,
                status_code,
                headers,
                error_code=(
                    _response_error_code(response) if response is not None else None
                ),
                response_body=response_body,
            )

    if OpenAITimeoutError is not None and isinstance(error, OpenAITimeoutError):
        return APITimeoutError(
            error_message,
            provider,
            error_code="timeout",
            original_error=error,
        )

    if OpenAIConnectionError is not None and isinstance(error, OpenAIConnectionError):
        return APIConnectionError(
            error_message,
            provider,
            error_code="connection_error",
            original_error=error,
        )

    # httpx errors (if SDK exceptions not available or not matched)
    try:
        import httpx
    except ImportError:
        pass
    else:
        if isinstance(
            error,
            (httpx.TimeoutException, httpx.TransportError, httpx.HTTPStatusError),
        ):
            return map_httpx_error(error, provider)

    # Generic error
    return ProviderError(
        error_message,
        provider,
        original_error=error,
    )


def map_anthropic_error(error: Exception, provider: str = "anthropic") -> ProviderError:
    """
    Map Anthropic API exceptions to unified error types.

    Handles httpx errors from Anthropic SDK requests.

    Args:
        error: Original exception from Anthropic SDK
        provider: Provider name (default: "anthropic")

    Returns:
        Mapped ProviderError subclass
    """
    return map_httpx_error(
        error,
        provider,
        authentication_safe_message="Invalid Anthropic API key. Please check your API key.",
        not_found_safe_message="Model or endpoint not found. Check your configuration.",
    )


def is_model_not_supported_error(exc: BaseException, model: str) -> bool:
    """Match a typed model rejection without treating generic request errors as one."""
    if not isinstance(model, str) or not model.strip():
        return False
    info = structured_error_info(exc)
    if info.error_code in {
        "model_not_supported",
        "unsupported_model",
        "model_not_found",
    }:
        return True
    if info.error_class != "invalid_request":
        return False

    message = str(exc)[:4096]
    exact_model = model.strip()
    if exact_model not in message:
        return False
    message = message.replace(exact_model, "<model>")
    model_ref = r"""[`"']?<model>[`"']?"""
    patterns = (
        rf"{model_ref}\s+model\s+(?:is\s+)?not\s+supported\b",
        rf"\bmodel\s+{model_ref}\s+(?:is\s+)?not\s+supported\b",
        rf"\bunsupported\s+model\s*[:=]?\s*{model_ref}",
        rf"{model_ref}\s+(?:is\s+)?unsupported\b",
        rf"\bmodel\s+{model_ref}\s+(?:is\s+)?unsupported\b",
        rf"{model_ref}\s+(?:model\s+)?(?:was\s+)?not\s+found\b",
        rf"\bmodel\s+{model_ref}\s+(?:was\s+)?not\s+found\b",
        rf"{model_ref}\s+does\s+not\s+exist\b",
    )
    return any(re.search(pattern, message, re.IGNORECASE) for pattern in patterns)
