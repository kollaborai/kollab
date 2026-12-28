"""
Pydantic models for LLM provider configuration and responses.

Provides validated data models for:
- Provider configuration (OpenAI, Anthropic, Azure OpenAI)
- Streaming response chunks
- Content blocks (text, tool use, tool results, thinking)
- Usage information
- Unified response format
"""

import re
from enum import Enum
from typing import Any, Dict, List, Literal, Optional, Union
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, PrivateAttr, field_validator, model_validator

from kollabor_ai.base_url import https_or_local_base_url


class AuthType(str, Enum):
    """Authentication type for providers."""

    API_KEY = "api_key"
    OAUTH = "oauth"


class ProviderType(str, Enum):
    """Supported LLM provider types."""

    OPENAI = "openai"
    ANTHROPIC = "anthropic"
    AZURE_OPENAI = "azure_openai"
    CUSTOM = "custom"
    OPENROUTER = "openrouter"
    OPENAI_RESPONSES = "openai_responses"
    GEMINI = "gemini"


# What an address cannot hold, not even written in code.
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def _can_be_sent(headers: Dict[str, str]) -> bool:
    """Whether the HTTP client sends messages with these headers. The client itself is asked, without a connection."""
    import h11
    import httpx

    try:
        for body in (b"", b"{}"):  # a length of its own in the headers fits one of them at most
            request = httpx.Request("POST", "http://localhost", headers=headers, content=body)
            connection = h11.Connection(h11.CLIENT)
            connection.send(h11.Request(method="POST", target="/", headers=request.headers.raw))
            connection.send(h11.Data(data=body))
            connection.send(h11.EndOfMessage())
    except (h11.LocalProtocolError, UnicodeEncodeError):
        return False
    return True


class ProviderConfig(BaseModel):
    """
    Base provider configuration.

    All providers inherit from this base configuration.
    Subclasses add provider-specific validation and fields.
    """

    provider: ProviderType
    auth_type: AuthType = AuthType.API_KEY
    api_key: str = Field(..., min_length=1)
    base_url: Optional[str] = None
    model: str = Field(..., min_length=1)
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    # Max OUTPUT tokens to request. The old default (128000) reserved most of
    # the context window for output that's never more than a few thousand
    # tokens, leaving almost no room for input — large reads then tripped the
    # provider window and the call came back empty. Interactive/agent responses
    # fit comfortably in 16k; override per-profile for big-generation tasks.
    max_tokens: int = Field(default=16384, ge=1)
    # Total context window (input + output) the model accepts. Compaction and
    # the tool-output budget size themselves against it; requests are never
    # trimmed to fit. Normally set from the model registry at config-creation time; this
    # default is only the fallback for an unknown model — kept conservative
    # (200k, the common floor) so an unknown model can't silently over-send.
    context_window: int = Field(default=200000, ge=1)
    top_p: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    # Reasoning effort. Opt-in: empty/None means the request carries no effort
    # field at all and the model uses its own default, so models that don't
    # accept one keep working. Each provider sends it in its native shape
    # (Anthropic output_config.effort, OpenAI reasoning_effort, Responses
    # reasoning.effort).
    effort: Optional[str] = None
    timeout: Optional[float] = Field(default=120.0, ge=0)
    extra_headers: Optional[Dict[str, str]] = None

    def _headers(self) -> Dict[str, str]:
        """The HTTP headers that this provider makes of its settings."""
        return {"Authorization": f"Bearer {self.api_key}"}

    @field_validator("model")
    @classmethod
    def validate_model(cls, v: str) -> str:
        v.encode()  # half a character, as a broken JSON escape leaves it, cannot be sent (#3353)
        return v

    @model_validator(mode="after")
    def validate_headers(self) -> "ProviderConfig":
        """The client would refuse it at every message, and call that a network error (#3353)."""
        if not _can_be_sent(self._headers()):
            raise ValueError("The API key or another setting makes a header that cannot be sent")
        return self

    @field_validator("base_url")
    @classmethod
    def validate_base_url(cls, v: Optional[str]) -> Optional[str]:
        """
        Validate base URL is HTTPS (except localhost).

        Args:
            v: Base URL to validate

        Returns:
            Validated URL or None

        Raises:
            ValueError: If URL is not HTTPS (and not localhost)
        """
        return https_or_local_base_url(
            v,
            "Base URL",
            "Localhost is the only exception to this requirement.",
        )

    @field_validator("temperature")
    @classmethod
    def validate_temperature(cls, v: float) -> float:
        """
        Validate temperature is in valid range.

        Args:
            v: Temperature value

        Returns:
            Validated temperature

        Raises:
            ValueError: If temperature is out of range
        """
        if not 0.0 <= v <= 2.0:
            raise ValueError(f"Temperature must be between 0.0 and 2.0, got {v}")
        return v


class OpenAIConfig(ProviderConfig):
    """
    OpenAI provider configuration.

    Validates OpenAI-specific API key format and base URL.
    """

    provider: Literal[ProviderType.OPENAI] = ProviderType.OPENAI
    organization: Optional[str] = None
    api_key_format: Literal["sk-", "sk-proj-"] = "sk-"

    def _headers(self) -> Dict[str, str]:
        return {**super()._headers(), "OpenAI-Organization": self.organization or ""}

    @model_validator(mode="after")
    def validate_openai_api_key(self) -> "OpenAIConfig":
        """Validate OpenAI API key is not empty."""
        if not self.api_key or not self.api_key.strip():
            raise ValueError("OpenAI API key cannot be empty")
        return self

    @field_validator("base_url")
    @classmethod
    def validate_openai_base_url(cls, v: Optional[str]) -> Optional[str]:
        """
        Validate OpenAI base URL.

        Args:
            v: Base URL to validate

        Returns:
            Validated URL or None

        Raises:
            ValueError: If URL is invalid
        """
        return https_or_local_base_url(
            v,
            "OpenAI base URL",
            "Use https://api.openai.com/v1 or your custom HTTPS endpoint.",
        )


class AnthropicConfig(ProviderConfig):
    """
    Anthropic provider configuration.

    Validates Anthropic-specific API key format and version.
    """

    provider: Literal[ProviderType.ANTHROPIC] = ProviderType.ANTHROPIC
    api_version: str = Field(default="2023-06-01")
    # Retained for profile compatibility; APICommunicationService owns the
    # actual retry loop so all providers share one bounded policy.
    max_retries: int = Field(default=2, ge=0, le=5)

    def _headers(self) -> Dict[str, str]:
        return {"x-api-key": self.api_key}

    @field_validator("api_key")
    @classmethod
    def validate_anthropic_api_key(cls, v: str) -> str:
        """Validate Anthropic API key is not empty."""
        if not v or not v.strip():
            raise ValueError("Anthropic API key cannot be empty")
        return v

    @field_validator("api_version")
    @classmethod
    def validate_api_version(cls, v: str) -> str:
        """
        Validate Anthropic API version.

        Args:
            v: API version string

        Returns:
            Validated version

        Raises:
            ValueError: If version format is invalid
        """
        # YYYY-MM-DD, and nothing after it: it goes into a header.
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", v):
            raise ValueError(
                f"Anthropic API version must be in YYYY-MM-DD format, got: {v}"
            )
        return v


class CustomConfig(ProviderConfig):
    """
    Custom OpenAI-compatible provider configuration.

    For local LLMs and custom endpoints (vLLM, Ollama, LM Studio, etc.).
    """

    provider: Literal[ProviderType.CUSTOM] = ProviderType.CUSTOM
    base_url: Optional[str] = None  # Custom endpoint URL
    api_key: str = Field(default="", min_length=0)  # Override to allow empty key
    timeout: Optional[float] = Field(default=120.0, ge=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def validate_headers(self) -> "CustomConfig":
        """This provider's client sends any text, but no control character, and one sign-in at a time (#3353)."""
        if re.search(r"[\x00-\x08\x0a-\x1f\x7f]", self.api_key):
            raise ValueError("The API key has a character that cannot be sent")
        if self.api_key and "@" in urlsplit(self.base_url or "").netloc:
            raise ValueError("An address with a user name cannot have an API key as well")
        return self


class OpenRouterConfig(ProviderConfig):
    """
    OpenRouter provider configuration.

    OpenRouter is an OpenAI-compatible API gateway providing access to multiple
    LLM models from various providers through a unified interface.

    Features:
    - Unified API for 100+ models from OpenAI, Anthropic, Google, Meta, etc.
    - Automatic model routing and fallback
    - Cost tracking and analytics
    - Site tracking via HTTP-Referer and X-Title headers

    Configuration:
        api_key: OpenRouter API key (get from openrouter.ai/settings/keys)
        base_url: Optional custom endpoint (default: https://openrouter.ai/api/v1)
        model: Model identifier (e.g., "openai/gpt-4", "anthropic/claude-3-sonnet")
        http_referer: Optional site URL for rankings (recommended)
        x_title: Optional site name for rankings (recommended)
    """

    provider: Literal[ProviderType.OPENROUTER] = ProviderType.OPENROUTER
    http_referer: Optional[str] = None  # Site URL for OpenRouter rankings
    x_title: Optional[str] = None  # Site name for OpenRouter rankings

    def _headers(self) -> Dict[str, str]:
        return {**super()._headers(), "HTTP-Referer": self.http_referer or "", "X-Title": self.x_title or ""}

    @field_validator("base_url")
    @classmethod
    def validate_openrouter_base_url(cls, v: Optional[str]) -> Optional[str]:
        """
        Validate OpenRouter base URL.

        Args:
            v: Base URL to validate

        Returns:
            Validated URL or None (defaults to https://openrouter.ai/api/v1)

        Raises:
            ValueError: If URL is invalid
        """
        return https_or_local_base_url(
            v,
            "OpenRouter base URL",
            "Use https://openrouter.ai/api/v1 or your custom HTTPS endpoint.",
        )


class AzureOpenAIConfig(ProviderConfig):
    """
    Azure OpenAI provider configuration.

    Adds Azure-specific fields like deployment ID and API version.
    """

    provider: Literal[ProviderType.AZURE_OPENAI] = ProviderType.AZURE_OPENAI
    azure_endpoint: str = Field(..., min_length=1)
    api_version: str = Field(default="2024-02-15-preview")
    deployment_id: Optional[str] = None

    def _headers(self) -> Dict[str, str]:
        return {"api-key": self.api_key}

    @field_validator("azure_endpoint")
    @classmethod
    def validate_azure_endpoint(cls, v: str) -> str:
        """
        Validate Azure OpenAI endpoint.

        Args:
            v: Endpoint URL

        Returns:
            Validated endpoint

        Raises:
            ValueError: If endpoint is invalid
        """
        if not v.startswith("https://"):
            raise ValueError(
                f"Azure endpoint must use HTTPS, got: {v}. "
                "Format: https://<resource>.openai.azure.com"
            )
        return v

    @model_validator(mode="after")
    def validate_address(self) -> "AzureOpenAIConfig":
        """The deployment, else the model, is part of the address, and so is the version (#3353)."""
        name = self.deployment_id or self.model
        (name + self.api_version).encode()
        if _CONTROL.search(name):
            raise ValueError("The deployment or the model has a character that an address cannot hold")
        return self

    @field_validator("api_key")
    @classmethod
    def validate_azure_api_key(cls, v: str) -> str:
        """
        Validate Azure OpenAI API key.

        Azure keys are typically 32-character hex strings.

        Args:
            v: API key to validate

        Returns:
            Validated API key

        Raises:
            ValueError: If API key format is invalid
        """
        # Azure keys are typically 32 hex characters
        if len(v) < 20:
            raise ValueError(
                f"Azure OpenAI API key appears too short "
                f"(expected 32+ chars, got {len(v)})"
            )
        return v


class OpenAIResponsesConfig(ProviderConfig):
    """
    OpenAI Responses API provider configuration.

    The Responses API is OpenAI's new stateful API format with:
    - Different request format (input field, instructions parameter)
    - New streaming events (response.started, output_item.added, etc.)

    Configuration:
        api_key: OpenAI API key (sk- or sk-proj- prefix)
        model: Model identifier (default: codex, resolved to latest on login)
        store_responses: Enable server-side response storage for state management
    """

    provider: Literal[ProviderType.OPENAI_RESPONSES] = ProviderType.OPENAI_RESPONSES
    model: str = Field(default="codex")
    store_responses: bool = Field(default=True)

    @model_validator(mode="after")
    def validate_openai_responses_api_key(self) -> "OpenAIResponsesConfig":
        """Validate OpenAI Responses API key is not empty."""
        if not self.api_key or not self.api_key.strip():
            raise ValueError("OpenAI Responses API key cannot be empty")
        return self

    def _headers(self) -> Dict[str, str]:
        return {**super()._headers(), **(self.extra_headers or {})}


class GeminiConfig(ProviderConfig):
    """
    Google Gemini provider configuration.

    Supports both Gemini API and Vertex AI:
    - API Key: Generative Language API (generativelanguage.googleapis.com)
    - Vertex AI: For enterprise use with project_id and location

    Configuration:
        api_key: Gemini API key (no specific prefix requirement)
        model: Model identifier (default: gemini-3.6-flash)
        project_id: Optional Vertex AI project ID
        location: Optional Vertex AI location (e.g., 'us-central1')
    """

    provider: Literal[ProviderType.GEMINI] = ProviderType.GEMINI
    model: str = Field(default="gemini-3.6-flash")
    project_id: Optional[str] = None
    location: Optional[str] = None

    def _headers(self) -> Dict[str, str]:
        return {"x-goog-api-key": self.api_key}

    @field_validator("api_key", "model")
    @classmethod
    def validate_address(cls, v: str) -> str:
        """Both are part of the address here, which takes no control character (#3353)."""
        if _CONTROL.search(v):
            raise ValueError("The API key or the model has a character that cannot be sent")
        return v


class TextDelta(BaseModel):
    """Text content delta for streaming responses."""

    type: Literal["text"] = "text"
    content: str


class ToolCallDelta(BaseModel):
    """Tool call delta for streaming responses."""

    type: Literal["tool_call_delta"] = "tool_call_delta"
    tool_call_id: Optional[str] = None
    tool_name: Optional[str] = None
    tool_arguments_delta: Optional[str] = None


class ThinkingDelta(BaseModel):
    """Thinking content delta for extended thinking."""

    type: Literal["thinking"] = "thinking"
    content: str


class ImageGenerationDelta(BaseModel):
    """Safe progress update for a hosted image-generation tool."""

    type: Literal["image_generation"] = "image_generation"
    status: Literal["in_progress", "generating", "completed", "failed"]
    provider_reference: Optional[str] = None


StreamingDelta = Union[
    TextDelta,
    ToolCallDelta,
    ThinkingDelta,
    ImageGenerationDelta,
]


class TextContent(BaseModel):
    """Text content block in responses."""

    type: Literal["text"] = "text"
    text: str


class ToolUseContent(BaseModel):
    """Tool use content block in responses."""

    type: Literal["tool_use"] = "tool_use"
    id: str
    name: str
    input: Dict[str, Any]


class ToolResultContent(BaseModel):
    """Tool result content block in responses."""

    type: Literal["tool_result"] = "tool_result"
    tool_use_id: str
    content: str
    is_error: bool = False


class ThinkingContent(BaseModel):
    """Thinking content block for extended thinking."""

    type: Literal["thinking"] = "thinking"
    thinking: str


class GeneratedImageContent(BaseModel):
    """Metadata-only reference to a privately managed generated image."""

    type: Literal["generated_image"] = "generated_image"
    media_id: str
    media_type: Literal["image/png", "image/jpeg", "image/webp"]
    width: Optional[int] = Field(default=None, ge=1)
    height: Optional[int] = Field(default=None, ge=1)
    revised_prompt: Optional[str] = None
    provider_reference: Optional[str] = None

    def display_summary(self) -> str:
        """Return a terminal-safe summary with an opaque open action."""
        dimensions = (
            f", {self.width}x{self.height}"
            if self.width is not None and self.height is not None
            else ""
        )
        return (
            f"Generated image: {self.media_id} "
            f"({self.media_type}{dimensions})\n"
            f"Open: /artifact open {self.media_id}"
        )


ContentBlock = Union[
    TextContent,
    ToolUseContent,
    ToolResultContent,
    ThinkingContent,
    GeneratedImageContent,
]


class UsageInfo(BaseModel):
    """Token usage information for API responses."""

    prompt_tokens: int = Field(..., ge=0)
    completion_tokens: int = Field(..., ge=0)
    total_tokens: int = Field(..., ge=0)
    prompt_tokens_known: bool = True
    completion_tokens_known: bool = True
    # Prompt caching metrics (optional, provider-specific)
    # anthropic: cache_creation_input_tokens, cache_read_input_tokens
    # openai: prompt_tokens_details.cached_tokens (mapped to cache_read_tokens)
    cache_creation_tokens: int = Field(default=0, ge=0)
    cache_read_tokens: int = Field(default=0, ge=0)


class StreamingResponse(BaseModel):
    """
    Streaming response chunk from LLM API.

    Contains delta updates and optional usage information.
    """

    delta: StreamingDelta
    usage: Optional[UsageInfo] = None
    is_final: bool = Field(default=False)
    finish_reason: Optional[str] = None
    raw_chunk: Optional[Dict[str, Any]] = None
    # Opaque reasoning artifacts the provider needs back on later turns
    # (encrypted reasoning items, signed thinking blocks, thought signatures).
    # Shape: {"provider": str, "model": str, "items": [...]}. A stream emits
    # the complete dict once, on or before its final chunk.
    provider_reasoning: Optional[Dict[str, Any]] = None
    _raw_payload: Optional[Dict[str, Any]] = PrivateAttr(default=None)

    # Note: usage is intentionally optional even on final chunks.
    # Many OpenAI-compatible providers (GLM, etc.) omit usage from streaming
    # chunks entirely. The consumer falls back to zero counts when missing.


class UnifiedResponse(BaseModel):
    """
    Unified response format from any provider.

    Normalizes responses from different providers into a consistent format.
    """

    content: List[ContentBlock] = Field(default_factory=list)
    usage: UsageInfo
    model: str
    provider: ProviderType
    finish_reason: Optional[str] = None
    raw_response: Optional[Dict[str, Any]] = None
    # Same contract as StreamingResponse.provider_reasoning.
    provider_reasoning: Optional[Dict[str, Any]] = None

    @model_validator(mode="after")
    def validate_content_not_empty(self) -> "UnifiedResponse":
        """
        Validate that response has at least one content block.

        Returns:
            Validated response

        Raises:
            ValueError: If content is empty
        """
        if not self.content:
            raise ValueError("Unified response must contain at least one content block")
        return self

    def get_text_content(self) -> str:
        """
        Extract all text content from response.

        Returns:
            Concatenated text from all text blocks
        """
        text_parts = []
        image_summaries = []
        for block in self.content:
            if isinstance(block, TextContent):
                text_parts.append(block.text)
            elif isinstance(block, GeneratedImageContent):
                image_summaries.append(block.display_summary())

        text = "".join(text_parts)
        if image_summaries:
            image_text = "\n\n".join(image_summaries)
            return f"{text}\n\n{image_text}" if text else image_text
        return text

    def get_generated_images(self) -> List[GeneratedImageContent]:
        """Extract generated image references from the response."""
        return [
            block for block in self.content if isinstance(block, GeneratedImageContent)
        ]

    def get_tool_uses(self) -> List[ToolUseContent]:
        """
        Extract all tool use blocks from response.

        Returns:
            List of tool use content blocks
        """
        return [block for block in self.content if isinstance(block, ToolUseContent)]

    def get_thinking_content(self) -> Optional[str]:
        """
        Extract thinking content if present.

        Returns:
            Thinking text or None if not present
        """
        for block in self.content:
            if isinstance(block, ThinkingContent):
                return block.thinking
        return None
