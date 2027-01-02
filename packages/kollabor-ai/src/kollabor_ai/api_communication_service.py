"""API Communication Service for LLM requests.

Handles API communication with LLM endpoints using the provider system.
Integrates with ProviderRegistry for unified OpenAI/Anthropic/Azure/Custom support.
"""

import asyncio
import copy
import json
import logging
import math
import random
import re
import tempfile
import time
import traceback
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from kollabor_ai.conversation_logger import utc_stamp
from kollabor_ai.generated_image_artifacts import (
    GeneratedImageArtifactStore,
    redact_generated_image_data,
)
from kollabor_ai.goal_image_scope import (
    current_goal_image_request_scope,
    goal_image_diagnostics_active,
    guard_goal_image_diagnostics,
)
from kollabor_ai.message_content import (
    MessageContentError,
    combine_message_contents,
    contains_image_content,
    prepend_text,
    redact_error_media,
    redact_media_data,
)
from kollabor_ai.model_registry import may_support_vision
from kollabor_ai.profile_manager import LLMProfile
from kollabor_ai.providers.errors import (
    AuthenticationError,
    EmptyResponseError,
    ProviderError,
    structured_error_info,
)
from kollabor_ai.providers.errors import (
    is_context_overflow as is_context_overflow_info,
)
from kollabor_ai.providers.models import (
    GeneratedImageContent,
    ImageGenerationDelta,
    TextDelta,
    ThinkingDelta,
    ToolCallDelta,
    UnifiedResponse,
    UsageInfo,
)
from kollabor_ai.providers.openai_responses_transformer import (
    OpenAIResponsesTransformer,
)
from kollabor_ai.providers.registry import ProviderRegistry, create_config_from_profile
from kollabor_ai.providers.security import LoggingRedactor
from kollabor_ai.providers.transformers import ToolCallAccumulator
from kollabor_ai.raw_log import (
    LocalMessage,
    ProfileSnapshot,
    RawInteraction,
    RawRequest,
    RawResponse,
)
from kollabor_config.plugin_runs import guard_from_env

RETRY_BASE_DELAY_SECONDS = 5.0
RETRY_MAX_DELAY_SECONDS = 120.0
RETRY_JITTER_MIN = 0.75
RETRY_JITTER_MAX = 1.0

logger = logging.getLogger(__name__)


def _is_vision_input_rejection(error: BaseException) -> bool:
    """Recognize only typed invalid-request errors that reject image input."""
    info = structured_error_info(error)
    if info.error_code == "vision_not_supported":
        return True
    if info.error_code != "invalid_request":
        return False

    message = str(error)[:4096]
    if not re.search(
        r"\b(?:images?|vision|input_image|image_url)\b", message, re.I
    ):
        return False
    return bool(
        re.search(
            r"\b(?:unsupported|not supported|does not support|doesn't support|"
            r"does not accept|doesn't accept|cannot accept|can't accept|"
            r"not accepted)\b",
            message,
            re.I,
        )
    )


def _compact_wire_request_history(
    request: Dict[str, Any], previous: Dict[str, Any]
) -> tuple[Dict[str, Any], bool]:
    """Replace matching provider history prefixes with the new suffix."""
    compacted_request = copy.deepcopy(request)
    compacted = False
    history_keys = {"messages", "contents", "input"}

    def compact(current: Dict[str, Any], prior: Dict[str, Any]) -> None:
        nonlocal compacted
        for key, value in list(current.items()):
            previous_value = prior.get(key)
            if (
                key in history_keys
                and isinstance(value, list)
                and isinstance(previous_value, list)
                and len(value) >= len(previous_value)
                and value[: len(previous_value)] == previous_value
            ):
                current[key] = value[len(previous_value) :]
                compacted = True
            elif isinstance(value, dict) and isinstance(previous_value, dict):
                compact(value, previous_value)

    compact(compacted_request, previous)
    return compacted_request, compacted


class APICommunicationService:
    """Pure API communication service for LLM requests.

    Handles request formatting, response parsing,
    and error handling for LLM API communication using provider system.
    """

    def __init__(self, config, raw_conversations_dir, profile: LLMProfile):
        """Initialize API communication service.

        Args:
            config: Configuration manager for API settings
            raw_conversations_dir: Directory for raw interaction logs
            profile: LLM profile with configuration (resolves env vars -> config -> defaults)
        """
        self.config = config
        self.raw_conversations_dir = (
            Path(raw_conversations_dir) if raw_conversations_dir else None
        )

        # Disk safety for raw interaction logs. Matching request history is
        # stored as deltas, but responses and other payloads can still grow a
        # session file. Two bounds, both tunable, both 0 = disabled:
        #   - per-file cap: rotate to a new file once one session's log is huge
        #   - global cap: prune the oldest raw files across all project folders
        self._raw_max_file_bytes = int(
            config.get("kollabor.llm.raw_log_max_file_mb", 100) * 1024 * 1024
        )
        self._raw_max_total_bytes = int(
            config.get("kollabor.llm.raw_log_max_total_mb", 1024) * 1024 * 1024
        )
        # Enforce the global projects-data ceiling once at service start.
        self._prune_raw_logs()

        # Initialize from profile (resolves env vars through profile's getter methods)
        self.update_from_profile(profile)

        # Streaming (from config, not profile-specific)
        self.enable_streaming = config.get("kollabor.llm.enable_streaming", False)

        # Session tracking for raw log linking
        self.current_session_id: Optional[str] = None
        self._generated_image_store: Optional[GeneratedImageArtifactStore] = None
        self._generated_image_session_key: Optional[str] = None
        self.last_generated_images: List[GeneratedImageContent] = []

        # Provider-based communication
        self._provider: Any = None  # Initialized in initialize()
        # Bumped by every reinitialize_provider call, so a caller that swapped the
        # provider for a while can tell a later switch apart even when it hands
        # back the same profile and the registry the same cached provider.
        self._provider_generation = 0
        self._media_resolver: Optional[Callable[[str], Optional[str]]] = None
        self._operation_observer: Optional[Callable[..., Optional[int]]] = None
        self._provider_error: Optional[str] = (
            None  # Error message if provider init failed
        )
        # A request was refused since a provider last worked: the chat has said that none is available.
        self.refused_without_provider = False
        self._use_provider = True  # Always use provider system (no legacy fallback)
        self._initialized = False

        # Request cancellation support
        self.current_request_task: Optional[asyncio.Task[str]] = None
        self.cancel_requested = False
        # Signalled by cancel_current_request(). Task.cancel() cannot reach the
        # retry backoff -- between attempts the previous task is already
        # .done(), so there is nothing to cancel and ESC was a silent no-op
        # that waited out the sleep and then fired another request.
        self._cancel_event: Optional[asyncio.Event] = None
        # Serializes OAuth token refresh after a 401 so concurrent requests
        # don't spend the same (possibly rotating) refresh token twice.
        self._oauth_refresh_lock = asyncio.Lock()

        # Token usage tracking
        self.last_token_usage: Dict[str, int] = {}
        self.last_call_identity: Optional[tuple[str, str]] = None
        # True when the provider omitted usage and the streaming path had to
        # expose a local estimate. Consumers can label that value instead of
        # presenting it as exact accounting.
        self.last_token_usage_is_estimated = False

        # Native tool calling support
        self.last_tool_calls: List[Any] = []  # Tool calls from last response
        self.last_stop_reason = ""  # Stop reason from last response

        # Reasoning/thinking content from last response
        self.last_thinking_content: Optional[str] = None

        # Provider-native reasoning artifacts from the last response (encrypted
        # reasoning items, signed thinking blocks). The caller stores them on
        # the assistant history message; the provider re-sends them next turn.
        self.last_provider_reasoning: Optional[Dict[str, Any]] = None

        # Raw upstream payload from last response. For streaming providers
        # this is a list of raw SSE chunk dicts; for non-streaming it is the
        # provider's raw response dict wrapped in a single-element list.
        # Captured here so raw conversation logs reflect what the provider
        # actually sent (not just our post-processed view).
        self.last_raw_chunks: List[Dict[str, Any]] = []

        # Per-call linkage for the raw log. Set by call_llm — last_turn_id
        # always reflects the most recent call so the auto-continuation
        # loop in queue_processor can use it as parent_turn_id for the
        # follow-up call.
        self.last_turn_id: Optional[str] = None
        self._current_parent_turn_id: Optional[str] = None
        self._last_raw_log_session_id: Optional[str] = None
        self._last_raw_log_turn_id: Optional[str] = None
        self._last_raw_local_messages: List[LocalMessage] = []
        self._last_raw_wire_provider = ""
        self._last_raw_wire_request: Optional[Dict[str, Any]] = None

        # Tool accumulator mode (LEGACY vs EXPLICIT)
        self._use_explicit_accumulation = config.get(
            "kollabor.llm.use_explicit_tool_accumulation", False
        )
        self._debug_tool_stream_path = config.get(
            "kollabor.llm.debug_tool_stream_path", False
        )

        # Tool accumulator for streaming (provider system)
        self._tool_accumulator: Optional[ToolCallAccumulator] = None

        # Resource monitoring and statistics
        self._connection_stats: Dict[str, Any] = {
            "total_requests": 0,
            "failed_requests": 0,
            "last_activity": None,
            "session_creation_time": None,
            "connection_errors": 0,
        }

        # Store profile for provider creation
        self._profile = profile

        logger.info(
            f"API service initialized for provider={profile.provider} (profile: {profile.name})"
        )
        if self._debug_tool_stream_path:
            logger.info("Tool stream path debugging enabled")

    def set_media_resolver(
        self, resolver: Optional[Callable[[str], Optional[str]]]
    ) -> None:
        """Attach the session-local resolver used by provider serializers."""
        self._media_resolver = resolver
        if self._provider is not None:
            set_resolver = getattr(self._provider, "set_media_resolver", None)
            if callable(set_resolver):
                set_resolver(resolver)

    def _preserve_rejected_image_inputs(self, messages: List[Dict[str, Any]]) -> bool:
        """Persist managed uploads from a rejected turn under its private session."""
        if (
            self.raw_conversations_dir is None
            or not self.current_session_id
            or self._media_resolver is None
        ):
            return False

        media_ids = {
            source.get("media_id")
            for message in messages
            if isinstance(message, dict) and isinstance(message.get("content"), list)
            for part in message["content"]
            if isinstance(part, dict) and part.get("type") == "image"
            for source in [part.get("source")]
            if isinstance(source, dict)
            and source.get("kind") == "managed_upload"
            and isinstance(source.get("media_id"), str)
        }
        if not media_ids:
            return False

        try:
            from kollabor_engine.media_store import save_managed_upload_media

            conversations_dir = self.raw_conversations_dir.parent
            for media_id in media_ids:
                data_url = self._media_resolver(media_id)
                if not isinstance(data_url, str):
                    return False
                save_managed_upload_media(
                    conversations_dir, self.current_session_id, media_id, data_url
                )
        except Exception:
            logger.warning("Could not preserve rejected image as a session artifact")
            return False
        return True

    def set_operation_observer(
        self, observer: Optional[Callable[..., Optional[int]]]
    ) -> None:
        """Attach a best-effort observer for provider request lifecycle phases."""
        self._operation_observer = observer

    def _notify_operation_observer(
        self,
        phase: str,
        *,
        provider: str,
        request_id: str,
        operation_generation: int | None = None,
        begin: bool = False,
    ) -> int | None:
        observer = getattr(self, "_operation_observer", None)
        if not callable(observer):
            return None
        try:
            generation = observer(
                phase=phase,
                provider=provider,
                request_id=request_id,
                operation_generation=operation_generation,
                begin=begin,
            )
            return generation if isinstance(generation, int) else None
        except Exception:
            # Diagnostics must never affect provider requests or retries.
            logger.debug("Provider operation observer failed")
            return None

    def supports_image_input(self) -> bool:
        """Return whether the active model should receive native image input."""
        if self._provider is not None:
            if getattr(self._provider, "supports_vision", None) is True:
                return True
            provider = str(getattr(self._provider, "provider_name", "") or "")
            model = str(getattr(self._provider, "model", self.model) or "")
            return may_support_vision(model, provider)
        profile = getattr(self, "_profile", None)
        provider = getattr(profile, "get_provider", lambda: "")()
        model = getattr(profile, "get_model", lambda: self.model)()
        return may_support_vision(model, provider)

    def set_session_id(self, session_id: str) -> None:
        """Set current session ID for raw log linking.

        Args:
            session_id: Session identifier from conversation logger
        """
        self.current_session_id = session_id
        self._generated_image_session_key = session_id
        self._generated_image_store = GeneratedImageArtifactStore(
            self._generated_image_root(session_id)
        )
        self._configure_generated_image_store()
        logger.debug(f"API service session ID set to: {session_id}")

    def _generated_image_root(self, session_key: str) -> Path:
        """Build a private session directory without exposing it downstream."""
        safe_key = re.sub(r"[^A-Za-z0-9_.-]", "_", session_key)[:128] or "session"
        base = self.raw_conversations_dir or Path(tempfile.gettempdir()) / "kollab"
        return base / ".generated-images" / safe_key

    def _ensure_generated_image_store(self) -> GeneratedImageArtifactStore:
        if self._generated_image_store is None:
            session_key = self._generated_image_session_key or (
                f"session-{uuid.uuid4().hex}"
            )
            self._generated_image_session_key = session_key
            self._generated_image_store = GeneratedImageArtifactStore(
                self._generated_image_root(session_key)
            )
        return self._generated_image_store

    @staticmethod
    def _count_generated_image_items(raw_response: Any) -> int:
        """Count distinct hosted image items in a provider response."""
        if not isinstance(raw_response, dict):
            return 0
        output = raw_response.get("output")
        if not isinstance(output, list):
            return 0

        image_ids: set[str] = set()
        count = 0
        for item in output:
            if (
                not isinstance(item, dict)
                or item.get("type") != "image_generation_call"
                # A service-reported failed image has no artifact to save; the
                # transformer turns it into text, so it is not "expected".
                or (item.get("status") == "failed" and not item.get("result"))
            ):
                continue
            item_id = item.get("id")
            if isinstance(item_id, str) and item_id:
                if item_id in image_ids:
                    continue
                image_ids.add(item_id)
            count += 1
        return count

    @staticmethod
    def _reported_failed_image(raw_response: Any) -> bool:
        """True when the service returned an image item marked failed."""
        output = raw_response.get("output") if isinstance(raw_response, dict) else None
        return isinstance(output, list) and any(
            isinstance(item, dict)
            and item.get("type") == "image_generation_call"
            and item.get("status") == "failed"
            for item in output
        )

    def _verify_generated_image_artifacts(
        self,
        raw_response: Any,
        *,
        image_generation_signaled: bool = False,
    ) -> None:
        """Reject image success unless every item has a readable private file."""
        expected = self._count_generated_image_items(raw_response)
        if (
            expected == 0
            and not image_generation_signaled
            and not self.last_generated_images
        ):
            return

        # Progress with no item at all means the stream lost it; a failed item
        # the service reported already reaches the model as text.
        if (
            expected == 0
            and image_generation_signaled
            and not self._reported_failed_image(raw_response)
        ):
            provider = (
                getattr(self._provider, "provider_name", None)
                or getattr(self, "provider_type", None)
                or "provider"
            )
            raise ProviderError(
                "image generation emitted progress but no completed image item",
                provider=str(provider),
                error_code="image_artifact_persistence_failed",
            )

        store = self._generated_image_store
        actual = [
            image
            for image in self.last_generated_images
            if store is not None and store.is_reopenable(image.media_id)
        ]
        if expected != len(self.last_generated_images) or len(actual) != expected:
            provider = (
                getattr(self._provider, "provider_name", None)
                or getattr(self, "provider_type", None)
                or "provider"
            )
            raise ProviderError(
                "image generation completed without a valid saved artifact "
                f"(expected {expected}, saved {len(actual)})",
                provider=str(provider),
                error_code="image_artifact_persistence_failed",
            )

    def _configure_generated_image_store(self) -> None:
        """Push per-conversation state into the provider before each call.

        Attaches the session-private artifact store and the session id (the
        ChatGPT/Codex backend keys cache routing on it) to providers that
        accept them.
        """
        if self._provider is None:
            return
        set_store = getattr(self._provider, "set_generated_image_store", None)
        if callable(set_store):
            set_store(self._ensure_generated_image_store())
        set_session = getattr(self._provider, "set_session_context", None)
        if callable(set_session):
            set_session(self.current_session_id)

    def open_generated_artifact(self, media_id: str) -> bool:
        """Open one generated image by opaque media ID."""
        store = self._generated_image_store
        return bool(store and store.open_media(media_id))

    def update_from_profile(self, profile: LLMProfile) -> None:
        """Update API settings from a profile.

        Uses profile getter methods that resolve env var -> config -> default.

        Args:
            profile: LLMProfile with configuration
        """
        old_model = getattr(self, "model", None)

        # Get all values from profile (getter methods resolve env vars)
        self.model = profile.get_model()
        self.temperature = profile.get_temperature()
        self.max_tokens = profile.get_max_tokens()
        self.timeout = profile.get_timeout()

        # Update stored profile for provider recreation
        self._profile = profile

        # Always use provider system (all profiles must have provider field)
        logger.info(
            f"Profile '{profile.name}' uses provider system: {profile.provider}"
        )

        if old_model:
            logger.info(f"API service updated: {old_model} -> {self.model}")

    @property
    def provider_type(self) -> str:
        return self._profile.provider if self._profile else ""

    @property
    def effective_provider_type(self) -> str:
        """Provider that will receive the next request, including voice swaps."""
        provider = getattr(self, "_provider", None)
        return str(
            getattr(provider, "provider_name", None)
            or getattr(self, "provider_type", "")
        )

    @property
    def effective_model(self) -> str:
        """Model configured on the provider that will receive the next request."""
        provider = getattr(self, "_provider", None)
        config = getattr(provider, "config", None)
        return str(
            getattr(config, "model", None)
            or getattr(provider, "model", None)
            or getattr(self, "model", "")
        )

    def cancel_current_request(self):
        """Cancel the current API request, including any retry backoff."""
        self.cancel_requested = True
        # Wake a sleeping retry backoff. Must fire regardless of task state --
        # during backoff the previous attempt's task is already .done(), which
        # is exactly the window where cancellation used to be dropped.
        if self._cancel_event is not None:
            self._cancel_event.set()
        if self.current_request_task and not self.current_request_task.done():
            logger.info("Cancelling current API request")
            self.current_request_task.cancel()
        else:
            logger.debug("No active API request to cancel")

    async def initialize(self) -> bool:
        """Initialize provider with proper error handling.

        Returns:
            True if provider initialized successfully, False if there was
            an error (app can still run, user can fix via /setup)
        """
        if self._initialized:
            return self._provider is not None

        # Initialize provider system (handles its own errors gracefully)
        await self._initialize_provider()

        self._initialized = True
        self._connection_stats["last_activity"] = time.time()

        if self._provider:
            logger.info("API service initialized successfully")
            return True
        else:
            logger.warning(
                "API service initialized with errors - provider not available. Use /setup to fix configuration."
            )
            return False

    async def _initialize_provider(
        self, expected_generation: Optional[int] = None
    ) -> None:
        """Initialize provider from profile configuration.

        Handles validation errors gracefully - logs warning and allows app
        to continue so user can fix the profile via /setup command.
        For OAuth profiles, auto-refreshes expired tokens before creating
        the provider.
        """
        if expected_generation is None:
            expected_generation = getattr(self, "_provider_generation", 0)

        try:
            # Auto-refresh OAuth tokens before creating provider
            if self._profile.auth_type == "oauth":
                await self._refresh_oauth_token(expected_generation)

            if expected_generation != getattr(self, "_provider_generation", 0):
                return

            # Convert profile to provider config
            provider_config = create_config_from_profile(
                self._profile.to_dict(),
            )

            # Get or create provider instance
            provider = await ProviderRegistry.get_provider(provider_config)
            if expected_generation != getattr(self, "_provider_generation", 0):
                return

            self._provider = provider
            self._provider_error = None
            set_resolver = getattr(provider, "set_media_resolver", None)
            if callable(set_resolver):
                set_resolver(self._media_resolver)
            self._configure_generated_image_store()
            self.refused_without_provider = False

            logger.info(
                f"Provider initialized: {provider.provider_name} (model={provider.model})"
            )

        except ValueError as e:
            # Config validation failed (e.g., wrong API key format for provider)
            if expected_generation != getattr(self, "_provider_generation", 0):
                return

            self._provider = None
            self._provider_error = (
                f"{self._profile.api_key_env} is not set on this computer. Set it and restart Kollab, "
                "or paste the key instead."
                if getattr(self._profile, "api_key_env", "") and not self._profile.get_api_key()
                else str(e)
            )
            logger.warning(
                "Profile '%s' has configuration error (%s). "
                "Use /setup to fix the configuration.",
                self._profile.name,
                type(e).__name__,
            )

        except Exception as e:
            # Other errors (network, etc.)
            if expected_generation != getattr(self, "_provider_generation", 0):
                return

            self._provider = None
            self._provider_error = str(e)
            logger.warning(
                "Failed to initialize provider for profile '%s' (%s). "
                "Use /setup to check configuration.",
                self._profile.name,
                type(e).__name__,
            )

    async def _refresh_oauth_token(
        self, expected_generation: Optional[int] = None
    ) -> None:
        """Refresh expired OAuth token and update profile in-place.

        Called before provider creation for OAuth profiles and again after a
        401 (``_refresh_oauth_after_401``). If refresh
        succeeds, updates self._profile.api_key with the fresh token
        and resolves the model to the latest available if still generic.
        If refresh fails (no refresh_token, network error), logs warning
        and continues with the stale token (provider will fail with 401).
        """
        try:
            from kollabor_ai.oauth import OAuthTokenStorage

            storage = OAuthTokenStorage()
            provider_name = "openai"  # only OAuth provider for now

            profile_name = (
                self._profile.name
                if self._profile.name != "openai-oauth"
                else None
            )
            if profile_name is None:
                # Read before the login, so a change in between is seen as one.
                mtime = storage.login_mtime(provider_name)
                if mtime is not None:
                    self._oauth_login_mtime = mtime
            tokens = await storage.load_tokens(
                provider_name,
                auto_refresh=True,
                profile_name=profile_name,
            )
            if (
                expected_generation is not None
                and expected_generation != getattr(self, "_provider_generation", 0)
            ):
                return

            if tokens:
                if tokens.access_token != self._profile.api_key:
                    self._profile.api_key = tokens.access_token
                    logger.info(
                        "OAuth token auto-refreshed for provider initialization"
                    )
                # Update extra headers if account_id changed
                if tokens.account_id:
                    if not self._profile.extra_headers:
                        self._profile.extra_headers = {}
                    self._profile.extra_headers["ChatGPT-Account-Id"] = (
                        tokens.account_id
                    )

                elif self._profile.extra_headers:
                    self._profile.extra_headers.pop("ChatGPT-Account-Id", None)

                # Resolve generic model name to latest available
                if self._profile.model in ("codex", ""):
                    await self._resolve_oauth_model(tokens)
            else:
                logger.warning(
                    "OAuth token refresh failed - token may be expired. Use /login openai to re-authenticate."
                )
        except Exception as e:
            logger.warning("OAuth token refresh error (%s)", type(e).__name__)

    async def _resolve_oauth_model(self, tokens) -> None:
        """Resolve generic 'codex' model name to the latest available model."""
        try:
            from kollabor_ai.oauth.openai_oauth import (
                pick_best_model,
                query_codex_models,
            )

            profile = self._profile
            revision = profile.revision
            models = await query_codex_models(tokens.access_token, tokens.account_id)
            # The lookup awaited: an edit or a profile swap made meanwhile wins.
            if self._profile is not profile or profile.revision != revision:
                logger.warning(
                    "Profile %r was edited while its model was being resolved; "
                    "keeping the newer settings",
                    profile.name,
                )
                return
            resolved = pick_best_model(models)
            if resolved != "codex":
                profile.model = resolved
                logger.info(f"Resolved OAuth model to: {resolved}")
        except Exception as e:
            logger.warning(f"Model resolution failed: {e}")

    async def shutdown(self):
        """Shutdown provider resources with comprehensive error handling."""
        if not self._initialized:
            return

        try:
            logger.info("Starting API communication service shutdown")

            # Cancel any active requests
            if self.current_request_task and not self.current_request_task.done():
                logger.info("Cancelling active request during shutdown")
                self.current_request_task.cancel()
                try:
                    await self.current_request_task
                except asyncio.CancelledError:
                    pass
                except Exception as e:
                    logger.error(f"Error cancelling request during shutdown: {e}")

            # Note: We don't shutdown provider here as it's a singleton
            # ProviderRegistry.shutdown_all() should be called at application shutdown

            self._initialized = False
            logger.info("API communication service shutdown complete")

        except Exception as e:
            logger.error(f"Error during API service shutdown: {e}")
            # Don't raise - we want cleanup to complete even if there are errors

    def _provider_unavailable_error(self) -> ProviderError:
        """Build a safe, profile-specific error for a missing stream provider, and note that it was needed."""
        self.refused_without_provider = True
        profile = getattr(self, "_profile", None)
        profile_name = getattr(profile, "name", None) or "active profile"
        provider = str(
            profile.get_provider() if profile is not None else "unknown"
        ).lower()
        if provider == "acp":
            message = (
                f"Profile {profile_name!r} uses ACP and cannot use the native "
                "provider stream; route this request through the ACP harness."
            )
        else:
            message = (
                f"Provider for profile {profile_name!r} is unavailable. Check "
                "the profile configuration and run /setup to reinitialize it."
            )
        return ProviderError(
            message,
            provider=provider,
            error_code="provider_unavailable",
            safe_message=message,
        )

    @guard_goal_image_diagnostics
    async def call_llm(self, *args: Any, **kwargs: Any) -> str:
        """Make a provider request, inside a plugin run's time and token limits."""
        # Snapshot before any await: voice turns may restore the provider as
        # soon as this request returns, before the queue consumes its usage.
        self.last_call_identity = (
            self.effective_provider_type,
            self.effective_model,
        )
        guard = guard_from_env()
        if guard is None:
            return await self._call_llm(*args, **kwargs)
        left = guard.check()
        self.last_token_usage = {}
        try:
            return await asyncio.wait_for(self._call_llm(*args, **kwargs), left)
        except TimeoutError:
            guard.check()  # raises, and records `timeout`, when it was ours
            raise
        finally:
            usage = self.last_token_usage or {}
            guard.add(
                usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0),
                str(getattr(self, "model", "") or ""),
                str(self.provider_type or "") if getattr(self, "_profile", None) else "",
                cached=usage.get("cache_read_tokens") or 0,
            )

    async def _call_llm(
        self,
        conversation_history: List[Dict[str, Any]],
        streaming_callback=None,
        tools: Optional[List[Dict[str, Any]]] = None,
        on_rate_limit=None,
        turn_id: Optional[str] = None,
        parent_turn_id: Optional[str] = None,
        may_be_empty: bool = False,
        **provider_kwargs: Any,
    ) -> str:
        """Make API call to LLM with conversation history and robust error handling.

        Args:
            conversation_history: List of conversation messages
            streaming_callback: Optional callback for streaming content chunks
            tools: Optional list of tool definitions for native function calling
            turn_id: Optional explicit turn id for the raw log entry. If
                omitted, a uuid is generated. The chosen id is exposed on
                ``self.last_turn_id`` so callers (notably the
                auto-continuation loop) can pass it as ``parent_turn_id``
                on follow-up calls.
            parent_turn_id: Optional. When set, the raw log entry for this
                call records ``continuation_of=<parent_turn_id>`` so a
                truncated-and-resumed response can be stitched back to the
                turn that started it.
            may_be_empty: The model may have nothing left to write: an empty
                answer is taken as one, not retried as a failure.
            **provider_kwargs: Provider-native request options forwarded to
                the provider call, for example ``effort``.

        Returns:
            LLM response content

        Raises:
            RuntimeError: If provider not initialized
            asyncio.CancelledError: If request was cancelled
            Exception: For API communication errors
        """
        # Reset cancellation flag. Created here, not in __init__, so the Event
        # binds to the running loop rather than whichever loop constructed us.
        self.cancel_requested = False
        self._cancel_event = asyncio.Event()

        # Store streaming callback for use in handlers
        self.streaming_callback = streaming_callback

        # Stash linkage for _log_raw_interaction. last_turn_id is also
        # readable by the caller after the call returns.
        self.last_turn_id = turn_id or str(uuid.uuid4())
        self._current_parent_turn_id = parent_turn_id

        # Once visible streaming output has reached the caller, retrying the
        # same request would replay tokens and duplicate the user's response.
        # Keep this state across attempts so the outer retry loop can stop at
        # that boundary.
        stream_has_emitted = False
        self.last_call_streamed = False  # a failed turn's fallback reads it (#548)

        async def tracked_streaming_callback(chunk):
            nonlocal stream_has_emitted
            if chunk:
                stream_has_emitted = True
                self.last_call_streamed = True
                if operation_started:
                    self._notify_operation_observer(
                        "provider_streaming",
                        provider=provider_name,
                        request_id=operation_request_id,
                        operation_generation=operation_generation,
                    )
            if streaming_callback:
                await streaming_callback(chunk)

        provider_streaming_callback = (
            tracked_streaming_callback if streaming_callback else None
        )

        # Update activity tracking
        self._connection_stats["total_requests"] += 1
        self._connection_stats["last_activity"] = time.time()

        # Prepare messages for API
        messages = self._prepare_messages(conversation_history)
        self._provider_kwargs = dict(provider_kwargs)

        # Use provider system (always enabled)
        if self._provider is None:
            raise self._provider_unavailable_error()

        has_image_input = any(
            isinstance(message, dict) and contains_image_content(message.get("content"))
            for message in messages
        )
        if has_image_input and not self.supports_image_input():
            raise ProviderError(
                f"model '{self.model}' does not accept image input",
                provider=str(getattr(self._provider, "provider_name", "unknown")),
                error_code="vision_not_supported",
            )

        try:
            max_retries = max(0, int(self.config.get("kollabor.llm.max_retries", 5)))
        except (TypeError, ValueError):
            max_retries = 5
        base_delay = RETRY_BASE_DELAY_SECONDS
        operation_request_id = uuid.uuid4().hex
        operation_generation: int | None = None
        operation_started = False
        provider_name = str(
            getattr(self._provider, "provider_name", self.provider_type) or ""
        )

        for attempt in range(max_retries + 1):
            request_start = time.time()
            try:
                if not operation_started:
                    operation_generation = self._notify_operation_observer(
                        "provider_request",
                        provider=provider_name,
                        request_id=operation_request_id,
                        begin=True,
                    )
                    operation_started = True
                else:
                    self._notify_operation_observer(
                        "provider_request",
                        provider=provider_name,
                        request_id=operation_request_id,
                        operation_generation=operation_generation,
                    )
                # Wrap provider call in a task so cancel_current_request()
                # can actually cancel the in-flight HTTP request
                self.current_request_task = asyncio.ensure_future(
                    self._call_provider(messages, tools, provider_streaming_callback)
                )

                try:
                    content = await self.current_request_task
                except EmptyResponseError as empty:
                    if not may_be_empty or empty.error_code != "empty_response":
                        raise
                    # The provider gave up before it cleared what the answer before left
                    # here: that one's tool calls would run again.
                    self.last_tool_calls, self.last_thinking_content = [], None
                    self.last_token_usage, self.last_stop_reason = {}, "stop"
                    content = ""
                self._notify_operation_observer(
                    "provider_response",
                    provider=provider_name,
                    request_id=operation_request_id,
                    operation_generation=operation_generation,
                )

                # Log raw interaction on success
                self._log_raw_interaction(
                    messages=messages,
                    tools=tools,
                    response_content=content,
                    duration=time.time() - request_start,
                )
                return str(content)

            except asyncio.CancelledError:
                self._notify_operation_observer(
                    "provider_cancelled",
                    provider=provider_name,
                    request_id=operation_request_id,
                    operation_generation=operation_generation,
                )
                self._log_raw_interaction(
                    messages=messages,
                    tools=tools,
                    cancelled=True,
                    duration=time.time() - request_start,
                )
                raise asyncio.CancelledError("API request cancelled by user")
            except Exception as e:
                # Classify by structured type and code only. Rendered text
                # carries provider names, login hints, and redactions — none of
                # it is classification signal (#549, #720).
                info = structured_error_info(e)
                error_str = LoggingRedactor.redact(redact_error_media(str(e)))
                error_code = getattr(e, "error_code", "") or info.error_code or ""
                is_rate_limit = info.error_class == "rate_limit"
                is_empty_response = info.error_class == "empty_response"
                is_context_overflow = is_context_overflow_info(info)

                # Server, connection, timeout, and network errors are transient.
                is_server_error = info.error_class == "server"
                is_transport_error = info.error_class in {"connection", "timeout"}
                is_transient_http = info.error_class == "transient_http"

                # A context overflow won't fix itself on retry — the request is
                # the same size each time. Surface it at once so the user can
                # /compact instead of spinning through five identical failures.
                is_retryable = (
                    is_rate_limit
                    or is_server_error
                    or is_transport_error
                    or is_transient_http
                    or is_empty_response
                ) and not is_context_overflow

                if is_retryable and stream_has_emitted:
                    logger.warning(
                        "Streaming provider failed after visible output; "
                        "not retrying to avoid replaying partial content: %s",
                        error_str[:120],
                    )
                    is_retryable = False

                if is_retryable and attempt < max_retries:
                    # Honor bounded server-directed delays. Fall back to bounded
                    # exponential backoff with jitter to avoid synchronized retries.
                    retry_after = getattr(e, "retry_after", None)
                    parsed_retry_after = None
                    if retry_after is not None:
                        try:
                            candidate = float(retry_after)
                        except (TypeError, ValueError):
                            candidate = None
                        if (
                            candidate is not None
                            and math.isfinite(candidate)
                            and candidate >= 0
                        ):
                            parsed_retry_after = candidate

                    if (
                        parsed_retry_after is not None
                        and parsed_retry_after > RETRY_MAX_DELAY_SECONDS
                    ):
                        logger.warning(
                            "Provider requested retry after %.1fs, above local cap %.1fs; not retrying: %s",
                            parsed_retry_after,
                            RETRY_MAX_DELAY_SECONDS,
                            error_str[:120],
                        )
                        self._connection_stats["failed_requests"] += 1
                        self._log_raw_interaction(
                            messages=messages,
                            tools=tools,
                            error=error_str,
                            duration=time.time() - request_start,
                        )
                        raise

                    if parsed_retry_after is not None:
                        delay = parsed_retry_after
                    else:
                        exponential_delay = min(
                            base_delay * (2 ** min(attempt, 10)),
                            RETRY_MAX_DELAY_SECONDS,
                        )
                        delay = min(
                            exponential_delay
                            * random.uniform(RETRY_JITTER_MIN, RETRY_JITTER_MAX),
                            RETRY_MAX_DELAY_SECONDS,
                        )

                    if is_rate_limit:
                        error_type = "Rate limited"
                    elif info.error_class == "timeout":
                        error_type = "Timeout"
                    elif is_transport_error:
                        error_type = "Transport error"
                    elif is_empty_response:
                        error_type = "Empty response"
                    else:
                        error_type = "Server error"
                    logger.warning(
                        f"{error_type} (attempt {attempt + 1}/{max_retries}), "
                        f"retrying in {delay:.0f}s: {error_str[:120]}"
                    )
                    if on_rate_limit and is_rate_limit:
                        try:
                            await on_rate_limit(attempt + 1, max_retries, int(delay))
                        except Exception:
                            pass
                    self._connection_stats["failed_requests"] += 1
                    self._log_raw_interaction(
                        messages=messages,
                        tools=tools,
                        error=f"{error_type}, retry {attempt + 1} in {delay:.0f}s",
                        duration=time.time() - request_start,
                    )
                    self._notify_operation_observer(
                        "provider_retry_wait",
                        provider=provider_name,
                        request_id=operation_request_id,
                        operation_generation=operation_generation,
                    )
                    await self._sleep_or_cancel(delay)
                    continue

                self._notify_operation_observer(
                    "provider_failed",
                    provider=provider_name,
                    request_id=operation_request_id,
                    operation_generation=operation_generation,
                )
                logger.error(f"Provider call failed: {type(e).__name__}: {error_str}")
                self._connection_stats["failed_requests"] += 1
                self._log_raw_interaction(
                    messages=messages,
                    tools=tools,
                    error=error_str,
                    duration=time.time() - request_start,
                )
                if has_image_input and _is_vision_input_rejection(e):
                    preserved = self._preserve_rejected_image_inputs(messages)
                    if preserved:
                        message = (
                            "This model rejected image input. The attachment was "
                            "saved as a private artifact in this session, but no "
                            "compatible image-reading connector is available. "
                            "Choose a model that supports images and resend it."
                        )
                    else:
                        message = (
                            "This model rejected image input, and no compatible "
                            "image-reading connector is available. Choose a model "
                            "that supports images and resend the attachment."
                        )
                    raise ProviderError(
                        message,
                        provider_name,
                        error_code="vision_not_supported",
                        safe_message=message,
                    ) from None
                # Typed provider errors keep their class so downstream
                # classification survives to the event stream (#720); the
                # boundary constructors already sanitize and redact them.
                if isinstance(e, ProviderError):
                    raise e from None
                rendered_chain = "".join(traceback.format_exception(e))
                if (
                    goal_image_diagnostics_active()
                    or error_str != str(e)
                    or LoggingRedactor.redact(rendered_chain) != rendered_chain
                ):
                    raise ProviderError(
                        error_str, provider_name, error_code=error_code or None
                    ) from None
                raise
            finally:
                self.current_request_task = None
        # Should never reach here — all paths return or raise
        raise RuntimeError("call_llm: exhausted retries without result")

    async def _sleep_or_cancel(self, delay: float) -> None:
        """Sleep for `delay`, or raise CancelledError as soon as ESC arrives.

        A plain asyncio.sleep() here made cancellation during retry backoff a
        no-op: the user pressed ESC, watched "retrying in 60s" run to
        completion, and then another request went out anyway.
        """
        if self.cancel_requested:
            raise asyncio.CancelledError("API request cancelled by user")
        if self._cancel_event is None:
            await asyncio.sleep(delay)
            return
        try:
            await asyncio.wait_for(self._cancel_event.wait(), timeout=delay)
        except asyncio.TimeoutError:
            return  # backoff elapsed untouched, retry as normal
        raise asyncio.CancelledError("API request cancelled during retry backoff")

    def _global_oauth(self) -> bool:
        """Whether this service uses the machine's ChatGPT login file."""
        return self._profile.auth_type == "oauth" and self._profile.name == "openai-oauth"

    async def _reload_global_oauth(self) -> None:
        """Follow the login file: another process, or a network device, may have
        refreshed, replaced or removed the login since the last request."""
        from kollabor_ai.oauth import OAuthTokenStorage

        storage = OAuthTokenStorage()
        mtime = storage.login_mtime("openai")
        seen = getattr(self, "_oauth_login_mtime", None)
        if mtime is None:
            if seen is not None or storage.is_off("openai"):
                removed = (
                    "The ChatGPT login was removed from this computer. "
                    "Sign in again (/login openai, or Settings > Providers)."
                )
                raise AuthenticationError(removed, "openai", safe_message=removed)
            return
        if mtime == seen:
            return
        self._oauth_login_mtime = mtime
        before = (self._profile.api_key, (self._profile.extra_headers or {}).get("ChatGPT-Account-Id"))
        await self._refresh_oauth_token()
        after = (self._profile.api_key, (self._profile.extra_headers or {}).get("ChatGPT-Account-Id"))
        if after != before:
            await self._initialize_provider()

    async def _call_provider(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]],
        streaming_callback,
    ) -> str:
        """One provider request, replayed once after a 401 on an OAuth profile.

        The OAuth access token is only refreshed when the provider is built, so
        a long session outlives it. A 401 means nothing was generated, so the
        replay cannot duplicate streamed output.
        """

        async def send() -> str:
            if self.enable_streaming:
                return await self._call_provider_stream(
                    messages, tools, streaming_callback
                )
            return await self._call_provider_nonstream(messages, tools)

        if self._global_oauth():
            await self._reload_global_oauth()
        rejected_key = self._profile.api_key
        try:
            result = await send()
        except AuthenticationError:
            if self._profile.auth_type != "oauth" or not (
                await self._refresh_oauth_after_401(rejected_key)
            ):
                raise
            rejected_key = self._profile.api_key
            result = await send()
        if self._global_oauth() and rejected_key != getattr(self, "_oauth_served_key", None):
            from kollabor_ai.oauth import OAuthTokenStorage

            self._oauth_served_key = rejected_key
            try:
                await OAuthTokenStorage().login_served("openai", rejected_key)
            except OSError as error:  # bookkeeping never costs the answer
                logger.warning("could not record the served login (%s)", type(error).__name__)
        return result

    async def _refresh_oauth_after_401(self, rejected_key: str) -> bool:
        """Refresh the OAuth token after a 401 and rebuild the provider.

        True when a replay can succeed: the token differs from ``rejected_key``,
        refreshed here or by a concurrent request that held the lock first.
        """
        async with self._oauth_refresh_lock:
            expected_generation = getattr(self, "_provider_generation", 0)
            if self._profile.api_key == rejected_key:
                restored = None
                if self._global_oauth():
                    from kollabor_ai.oauth import OAuthTokenStorage

                    restored = await OAuthTokenStorage().login_rejected("openai", rejected_key)
                    if expected_generation != getattr(self, "_provider_generation", 0):
                        return False
                if restored:
                    self._profile.api_key = restored.access_token
                    if not self._profile.extra_headers:
                        self._profile.extra_headers = {}
                    if restored.account_id:
                        self._profile.extra_headers["ChatGPT-Account-Id"] = restored.account_id
                    else:
                        self._profile.extra_headers.pop("ChatGPT-Account-Id", None)
                else:
                    await self._refresh_oauth_token(expected_generation)
                if expected_generation != getattr(self, "_provider_generation", 0):
                    return False
                if self._profile.api_key == rejected_key:
                    return False  # refresh failed (logged there); a replay would 401 again
                previous = (self._provider, self._provider_error)
                await self._initialize_provider(expected_generation)
                if expected_generation != getattr(self, "_provider_generation", 0):
                    return False
                if self._provider is None:  # rebuild failed: keep the old provider
                    self._provider, self._provider_error = previous
                    return False
        logger.warning(
            "OAuth access token rejected (401); refreshed it and replaying the request once"
        )
        return True

    async def _call_provider_nonstream(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
    ) -> str:
        """Make non-streaming API call using provider system.

        Args:
            messages: Conversation messages
            tools: Optional tool definitions

        Returns:
            Response content as string

        Raises:
            Exception: If provider call fails
        """
        logger.debug(f"Provider non-streaming call (model={self.model})")
        self._configure_generated_image_store()
        self.last_generated_images = []
        self.last_provider_reasoning = None

        # Call provider
        response: UnifiedResponse = await self._provider.call(
            messages=messages,
            tools=tools,
            **getattr(self, "_provider_kwargs", {}),
        )
        self.last_provider_reasoning = response.provider_reasoning

        # Extract token usage
        self.last_token_usage = {
            "prompt_tokens": response.usage.prompt_tokens,
            "completion_tokens": response.usage.completion_tokens,
            "prompt_tokens_known": response.usage.prompt_tokens_known,
            "completion_tokens_known": response.usage.completion_tokens_known,
            "total_tokens": response.usage.total_tokens,
            "cache_creation_tokens": response.usage.cache_creation_tokens,
            "cache_read_tokens": response.usage.cache_read_tokens,
        }
        self.last_token_usage_is_estimated = False

        # Extract tool calls for backward compatibility
        self.last_tool_calls = response.get_tool_uses()
        self.last_stop_reason = response.finish_reason or "stop"

        # Extract thinking/reasoning content
        self.last_thinking_content = response.get_thinking_content()

        # Capture raw upstream response for raw log
        self.last_raw_chunks = (
            [redact_generated_image_data(response.raw_response)]
            if response.raw_response
            else []
        )

        # Extract text content
        self.last_generated_images = response.get_generated_images()
        self._verify_generated_image_artifacts(response.raw_response)
        content = response.get_text_content()
        self._raise_if_empty_provider_response(content)

        logger.debug(
            f"Provider response received (tokens={response.usage.total_tokens}, "
            f"tool_calls={len(self.last_tool_calls)}, "
            f"thinking={'yes' if self.last_thinking_content else 'no'})"
        )

        return content

    async def _call_provider_stream(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
        streaming_callback=None,
    ) -> str:
        """Make streaming API call using provider system.

        Args:
            messages: Conversation messages
            tools: Optional tool definitions
            streaming_callback: Optional callback for streaming chunks

        Returns:
            Complete response content as string

        Raises:
            Exception: If provider stream fails
        """
        logger.debug(f"Provider streaming call (model={self.model})")
        self._configure_generated_image_store()
        self.last_generated_images = []
        self.last_provider_reasoning = None
        provider_reasoning: Optional[Dict[str, Any]] = None

        # A failed/missing usage trailer must not inherit the previous turn's
        # estimate state.
        self.last_token_usage_is_estimated = False

        # Initialize tool accumulator with mode from config
        use_legacy = not self._use_explicit_accumulation
        self._tool_accumulator = ToolCallAccumulator(legacy_mode=use_legacy)

        content_parts = []
        thinking_parts = []
        deferred_text_parts = []
        image_generation_signaled = False
        provider = self._provider
        if provider is None:
            raise self._provider_unavailable_error()
        defer_text_until_final = bool(
            getattr(provider, "supports_hosted_image_generation", False)
        )
        final_usage = None
        final_stop_reason = None
        accumulated_tools = []  # For EXPLICIT mode

        # Reset raw chunk buffer for this call. Streaming captures every
        # transformer-emitted raw_chunk so the raw log reflects what the
        # provider actually sent over the wire.
        self.last_raw_chunks = []

        try:
            # Stream provider responses
            async for streaming_response in provider.stream(
                messages=messages,
                tools=tools,
                **getattr(self, "_provider_kwargs", {}),
            ):
                # Check for cancellation
                if self.cancel_requested:
                    raise asyncio.CancelledError("Streaming request cancelled")

                # Capture raw upstream chunk for raw log (if transformer attached one)
                if streaming_response.raw_chunk is not None:
                    self.last_raw_chunks.append(
                        redact_generated_image_data(streaming_response.raw_chunk)
                    )

                # OpenAI Responses providers attach the unsanitized final
                # payload only as a private in-memory field. Transform it
                # inside the artifact boundary, while the public raw chunk
                # remains redacted for logging.
                if streaming_response.is_final:
                    raw_payload = getattr(streaming_response, "_raw_payload", None)
                    response_payload = (
                        raw_payload.get("response")
                        if isinstance(raw_payload, dict)
                        else None
                    )
                    output_items = (
                        response_payload.get("output", [])
                        if isinstance(response_payload, dict)
                        else []
                    )
                    has_generated_image = isinstance(output_items, list) and any(
                        isinstance(item, dict)
                        and item.get("type") == "image_generation_call"
                        for item in output_items
                    )
                    if has_generated_image:
                        try:
                            transformed = OpenAIResponsesTransformer.transform_response(
                                response_payload,
                                self.model,
                                artifact_store=self._ensure_generated_image_store(),
                            )
                            self.last_generated_images = (
                                transformed.get_generated_images()
                            )
                        except ProviderError:
                            raise
                        except Exception as exc:
                            raise ProviderError(
                                "image generation response could not be transformed",
                                provider="openai_responses",
                                error_code="image_artifact_persistence_failed",
                                original_error=exc,
                            ) from exc
                    self._verify_generated_image_artifacts(
                        response_payload,
                        image_generation_signaled=image_generation_signaled,
                    )

                # Handle delta types
                delta = streaming_response.delta

                # Text content
                if isinstance(delta, TextDelta):
                    content_chunk = delta.content
                    content_parts.append(content_chunk)

                    # Hosted-image responses are withheld until final artifact
                    # validation, so model prose cannot announce an image that
                    # was never persisted. Other providers keep live streaming.
                    if streaming_callback:
                        if defer_text_until_final or image_generation_signaled:
                            deferred_text_parts.append(content_chunk)
                        else:
                            await streaming_callback(content_chunk)

                # Thinking/reasoning content
                elif isinstance(delta, ThinkingDelta):
                    if delta.content:
                        thinking_parts.append(delta.content)

                # Tool call delta
                elif isinstance(delta, ImageGenerationDelta):
                    image_generation_signaled = True
                    logger.debug(
                        "Hosted image generation progress: %s",
                        delta.status,
                    )

                elif isinstance(delta, ToolCallDelta):
                    if self._debug_tool_stream_path:
                        logger.info(
                            "STREAM_TOOL_DELTA id=%r name=%r args_len=%d",
                            delta.tool_call_id,
                            delta.tool_name,
                            len(delta.tool_arguments_delta or ""),
                        )
                    # Always call add_delta — accumulator handles None ids internally
                    # (Anthropic uses index-based routing: id comes in content_block_start,
                    # subsequent input_json_delta chunks have tool_call_id=None)
                    completed_tools = self._tool_accumulator.add_delta(
                        tool_call_id=delta.tool_call_id,
                        name=delta.tool_name,
                        arguments_delta=delta.tool_arguments_delta,
                    )

                    # EXPLICIT mode: add_delta returns completed tools immediately
                    if self._use_explicit_accumulation and completed_tools:
                        accumulated_tools.extend(completed_tools)
                        logger.debug(
                            f"EXPLICIT mode: {len(completed_tools)} tools completed ({len(accumulated_tools)} total)"
                        )
                    if self._debug_tool_stream_path:
                        buf = (
                            self._tool_accumulator.get_buffer_status()
                            if self._tool_accumulator
                            else {}
                        )
                        logger.info(
                            "STREAM_TOOL_ACCUMULATOR buffers=%d completed_now=%d",
                            len(buf),
                            len(completed_tools or []),
                        )

                # Capture stop reason when available (e.g. "tool_use", "end_turn")
                if streaming_response.finish_reason:
                    final_stop_reason = streaming_response.finish_reason

                # A provider emits its complete reasoning dict once.
                if streaming_response.provider_reasoning:
                    provider_reasoning = streaming_response.provider_reasoning

                # Accumulate usage from any chunk that carries it
                # Anthropic sends input_tokens in message_start and
                # output_tokens in message_delta (not message_stop)
                if streaming_response.usage:
                    if final_usage is None:
                        final_usage = streaming_response.usage
                    else:
                        # Merge: accumulate across message_start (input) and
                        # message_delta (output) chunks
                        prompt = max(
                            final_usage.prompt_tokens,
                            streaming_response.usage.prompt_tokens,
                        )
                        completion = max(
                            final_usage.completion_tokens,
                            streaming_response.usage.completion_tokens,
                        )
                        cache_creation = max(
                            final_usage.cache_creation_tokens,
                            streaming_response.usage.cache_creation_tokens,
                        )
                        cache_read = max(
                            final_usage.cache_read_tokens,
                            streaming_response.usage.cache_read_tokens,
                        )
                        final_usage = UsageInfo(
                            prompt_tokens=prompt,
                            completion_tokens=completion,
                            prompt_tokens_known=(final_usage.prompt_tokens_known or
                                                 streaming_response.usage.prompt_tokens_known),
                            completion_tokens_known=(final_usage.completion_tokens_known or
                                                     streaming_response.usage.completion_tokens_known),
                            total_tokens=prompt + completion,
                            cache_creation_tokens=cache_creation,
                            cache_read_tokens=cache_read,
                        )

            # EXPLICIT mode completes a call inside add_delta only once its
            # arguments parse, so a no-argument call (empty buffer) is still
            # pending here. The accumulator returns only calls it has not handed
            # back yet, so this cannot duplicate one.
            if self._use_explicit_accumulation:
                accumulated_tools.extend(self._tool_accumulator.get_completed_tools())

            # Combine content
            content = "".join(content_parts)
            if self.last_generated_images:
                image_summary = "\n\n".join(
                    image.display_summary() for image in self.last_generated_images
                )
                content = f"{content}\n\n{image_summary}" if content else image_summary

            # Set token usage
            if final_usage:
                self.last_token_usage = {
                    "prompt_tokens": final_usage.prompt_tokens,
                    "completion_tokens": final_usage.completion_tokens,
                    "prompt_tokens_known": final_usage.prompt_tokens_known,
                    "completion_tokens_known": final_usage.completion_tokens_known,
                    "total_tokens": final_usage.total_tokens,
                    "cache_creation_tokens": final_usage.cache_creation_tokens,
                    "cache_read_tokens": final_usage.cache_read_tokens,
                }
                self.last_token_usage_is_estimated = False
            else:
                has_response_signal = bool(
                    content
                    or self.last_generated_images
                    or accumulated_tools
                    or thinking_parts
                    or self.last_raw_chunks
                )
                if has_response_signal:
                    # Some OpenAI-compatible providers omit usage from
                    # streams. Keep the context/status surfaces useful, but
                    # mark the fallback explicitly so it cannot be mistaken
                    # for billing precision.
                    estimated_prompt = self._estimate_stream_input_tokens(messages)
                    estimated_completion = len(content) // 4 if content else 0
                    self.last_token_usage = {
                        "prompt_tokens": estimated_prompt,
                        "completion_tokens": estimated_completion,
                        "prompt_tokens_known": False,
                        "completion_tokens_known": False,
                        "total_tokens": estimated_prompt + estimated_completion,
                        "cache_creation_tokens": 0,
                        "cache_read_tokens": 0,
                    }
                    self.last_token_usage_is_estimated = True
                    logger.debug(
                        "Provider stream omitted usage; using estimated tokens (input=%d, output=%d)",
                        estimated_prompt,
                        estimated_completion,
                    )
                else:
                    # Preserve the empty-response guard for a provider that
                    # yielded no chunks at all.
                    self.last_token_usage = {}
                    self.last_token_usage_is_estimated = False

            # Extract completed tool calls
            if self._use_explicit_accumulation:
                # EXPLICIT mode: tools already accumulated during streaming
                self.last_tool_calls = accumulated_tools
                logger.debug(
                    f"EXPLICIT mode: {len(accumulated_tools)} tools accumulated"
                )
            else:
                # LEGACY mode: batch retrieval at end
                self.last_tool_calls = self._tool_accumulator.get_completed_tools()
                logger.debug(
                    f"LEGACY mode: {len(self.last_tool_calls)} tools retrieved"
                )

            self.last_stop_reason = final_stop_reason or "stop"

            # Store accumulated thinking/reasoning content
            self.last_thinking_content = (
                "".join(thinking_parts) if thinking_parts else None
            )
            self.last_provider_reasoning = provider_reasoning

            logger.debug(
                f"Provider streaming complete (tokens={self.last_token_usage.get('total_tokens', 0)}, "
                f"tool_calls={len(self.last_tool_calls)}, "
                f"thinking={'yes' if self.last_thinking_content else 'no'})"
            )
            if self._debug_tool_stream_path:
                acc_status = (
                    self._tool_accumulator.get_buffer_status()
                    if self._tool_accumulator
                    else {}
                )
                logger.info(
                    "STREAM_TOOL_SUMMARY stop_reason=%r text_len=%d tool_calls=%d buffers=%d",
                    self.last_stop_reason,
                    len(content),
                    len(self.last_tool_calls),
                    len(acc_status),
                )

            if (
                self.last_stop_reason == "tool_calls"
                and not self.last_tool_calls
                and not content.strip()
            ):
                logger.warning(
                    "INCONSISTENT_TOOL_STOP: stop_reason=tool_calls but no tool calls "
                    "and empty text content. Possible provider payload inconsistency "
                    "or transformer/accumulator loss."
                )

            self._raise_if_empty_provider_response(content)

            if streaming_callback:
                for content_chunk in deferred_text_parts:
                    await streaming_callback(content_chunk)

            return content

        finally:
            # Reset tool accumulator
            if self._tool_accumulator:
                self._tool_accumulator.reset()

    def _estimate_stream_input_tokens(self, messages: List[Dict[str, Any]]) -> int:
        """Estimate stream input tokens when the provider omits usage."""
        provider_estimator = getattr(self._provider, "_estimate_input_tokens", None)
        if callable(provider_estimator):
            try:
                return max(0, int(provider_estimator(messages)))
            except (TypeError, ValueError):
                logger.debug("provider input-token estimator failed", exc_info=True)

        total_chars = 0
        for message in messages:
            content = message.get("content", "")
            if isinstance(content, str):
                total_chars += len(content)
            elif isinstance(content, list):
                for block in content:
                    if isinstance(block, dict):
                        total_chars += len(str(block.get("text", "") or ""))
            total_chars += 40
        return max(total_chars // 4, 1 if messages else 0)

    def _raise_if_empty_provider_response(self, content: str) -> None:
        """Reject provider responses with no observable response signal."""
        provider = (
            getattr(self._provider, "provider_name", None)
            or getattr(self, "provider_type", None)
            or "provider"
        )

        # A context-window overflow comes back as HTTP 200 with this stop
        # reason, zero usage, and no content. It must be caught explicitly: it
        # otherwise looks like a successful empty turn, gets saved, and every
        # later request inherits the same too-large history and fails the same
        # way. Output caps at the source (file reads, _cap_tool_output) and
        # compaction should keep us from ever getting here; this is the
        # backstop that makes the failure loud instead of silent.
        if (
            getattr(self, "last_stop_reason", None) or ""
        ) == "model_context_window_exceeded":
            raise EmptyResponseError(
                "context window exceeded — the conversation is larger than the "
                "model accepts. Older history must be compacted or cleared "
                "(/compact) before continuing.",
                provider=str(provider),
                error_code="context_window_exceeded",
            )

        if (content or "").strip():
            return
        if self.last_tool_calls or self.last_thinking_content:
            return
        token_usage = self.last_token_usage or {}
        total_tokens = int(token_usage.get("total_tokens") or 0)
        if self.last_raw_chunks or total_tokens:
            return

        raise EmptyResponseError(
            "provider returned no content, tool calls, thinking, usage, or raw chunks",
            provider=str(provider),
            error_code="empty_response",
        )

    def _prepare_messages(
        self, conversation_history: List[Any]
    ) -> List[Dict[str, Any]]:
        """Prepare conversation messages for API request.

        The whole history is sent; nothing is trimmed to fit. Compaction is
        what keeps a conversation inside the model's window.

        Args:
            conversation_history: Raw conversation history

        Returns:
            List of formatted messages for API
        """
        messages: list[dict[str, Any]] = []
        image_scope = current_goal_image_request_scope(self)
        carriers_found = 0
        for msg in conversation_history:
            # Handle both ConversationMessage objects and dicts
            if hasattr(msg, "role"):
                role, content = msg.role, msg.content
                meta: dict[str, Any] = getattr(msg, "metadata", {}) or {}
            else:
                role, content = msg["role"], msg["content"]
                meta = msg.get("metadata", {}) or {}

            if image_scope is not None and (
                msg is image_scope.carrier
                or getattr(msg, "_goal_image_marker", None) == image_scope.marker
            ):
                content = combine_message_contents([content, image_scope.parts])
                carriers_found += 1

            # Context blocks the model was given with this message (the queue
            # processor's injection rail). They go out with it on every later
            # request too, so the prompt prefix a provider cached never changes.
            if meta.get("injected_context"):
                content = prepend_text(
                    f"{meta['injected_context']}\n\n---\n\n", content
                )

            formatted: dict[str, Any] = {"role": role, "content": content}

            # Preserve tool_calls for assistant messages
            # (needed by Responses API to build function_call items)
            if meta.get("tool_calls") and meta.get("provider") != "acp":
                formatted["tool_calls"] = meta["tool_calls"]

            # Preserve tool_call_id for tool result messages
            # (needed by Responses API to build function_call_output items)
            if meta.get("tool_call_id"):
                formatted["tool_call_id"] = meta["tool_call_id"]

            # Provider-native reasoning artifacts for continuity. The key is
            # local-only: a provider reads it before stripping and re-sends it
            # only when provider and model match its own.
            if meta.get("provider_reasoning"):
                formatted["provider_reasoning"] = meta["provider_reasoning"]

            # Preserve HUD labels for raw logs. Provider adapters ignore
            # these keys, but _raw.jsonl consumers need to distinguish
            # instrumentation from real human user messages.
            if meta.get("agent_hud"):
                formatted["agent_hud"] = True
            if meta.get("agent_hud_sources"):
                formatted["agent_hud_sources"] = meta["agent_hud_sources"]

            if role == "assistant" and not content and "tool_calls" not in formatted:
                # A reply with nothing to say and no native call (a resumed
                # tool-only reply, a talked-over one): providers refuse it.
                continue
            messages.append(formatted)

        if image_scope is not None and carriers_found != 1:
            raise MessageContentError("goal image context is no longer available")
        return self._strip_leading_orphans(messages)

    @staticmethod
    def _strip_leading_orphans(
        messages: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """Keep the request window valid for the API.

        When compaction cuts mid-exchange, the window must still start on a
        real user turn: a leading assistant/tool message,
        or a tool result whose originating tool call was cut away, would be
        rejected (a tool_result must follow its tool_use). Drop such leading
        messages. Nothing is ever dropped to fit a token budget.
        If the entire bounded window is orphaned tool state, replace it with a
        recoverable user message rather than send an invalid
        function_call_output-only request.
        """
        original = list(messages)
        while messages:
            head = messages[0]
            content = head.get("content")
            is_tool_result = head.get("tool_call_id") is not None or (
                isinstance(content, list)
                and any(
                    isinstance(b, dict) and b.get("type") == "tool_result"
                    for b in content
                )
            )
            if len(messages) == 1 and not is_tool_result:
                # Preserve a sole non-tool turn (the current user/assistant
                # request); there is no orphaned function output to remove.
                break
            if head.get("role") in ("assistant", "tool") or is_tool_result:
                messages.pop(0)
            else:
                break
        if messages:
            return messages
        if not original:
            return [
                {
                    "role": "user",
                    "content": (
                        "[context recovery] No valid conversation input remained "
                        "after context preparation. Continue from the current turn."
                    ),
                }
            ]
        return [
            {
                "role": "user",
                "content": (
                    "[context recovery] Earlier tool state was trimmed before its "
                    "call owner. The previous tool result is unavailable in this "
                    "request; continue from the current turn."
                ),
            }
        ]

    def get_last_token_usage(self) -> Dict[str, int]:
        """Get token usage from last API call.

        Returns:
            Dictionary with token counts
        """
        return self.last_token_usage

    async def health_check(self) -> Dict[str, Any]:
        """Perform health check on provider service.

        Returns:
            Dictionary with health status information
        """
        health_status: Dict[str, Any] = {
            "healthy": True,
            "checks": {},
            "timestamp": time.time(),
        }

        # Check if provider is initialized
        provider_healthy = self._provider is not None and self._initialized
        health_status["checks"]["provider"] = {
            "healthy": provider_healthy,
            "provider_name": self._provider.provider_name if self._provider else None,
            "error": self._provider_error if not provider_healthy else None,
        }
        if not provider_healthy:
            health_status["healthy"] = False

        return health_status

    def get_provider_error(self) -> Optional[str]:
        """Get provider error message if initialization failed.

        Returns:
            Error message string or None if no error
        """
        return self._provider_error

    def is_provider_available(self) -> bool:
        """Check if provider is available for API calls.

        Returns:
            True if provider is initialized and ready
        """
        return self._provider is not None

    async def reinitialize_provider(self, profile: LLMProfile) -> bool:
        """Reinitialize provider with a new profile.

        Used when user changes profile via /llm command.

        Args:
            profile: New LLM profile configuration

        Returns:
            True if provider initialized successfully
        """
        self._provider_generation += 1
        expected_generation = self._provider_generation
        # Update stored profile
        self._profile = profile
        self._provider_error = None

        # Update settings from new profile
        self.update_from_profile(profile)

        # Reinitialize provider
        await self._initialize_provider(expected_generation)

        if expected_generation != getattr(self, "_provider_generation", 0):
            return False

        if self._provider:
            logger.info(f"Provider reinitialized for profile '{profile.name}'")
            return True
        else:
            logger.warning(
                "Provider reinitialization failed. "
                "Use /setup to check configuration."
            )
            return False

    def get_connection_stats(self) -> Dict[str, Any]:
        """Get connection statistics.

        Returns:
            Dictionary with connection stats
        """
        return dict(self._connection_stats)

    def get_api_stats(self) -> Dict[str, Any]:
        """Get API communication statistics.

        Returns:
            Dictionary with API statistics
        """
        return {
            "model": self.model,
            "temperature": self.temperature,
            "timeout": self.timeout,
            "streaming_enabled": self.enable_streaming,
            "connection_stats": self.get_connection_stats(),
        }

    def _log_raw_interaction(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
        response_content: Optional[str] = None,
        cancelled: bool = False,
        error: Optional[str] = None,
        duration: float = 0.0,
    ) -> None:
        """Log a raw API request/response round-trip.

        Builds a typed ``RawInteraction`` with conversation and provider
        request history compacted against the preceding turn when possible.

        Args:
            messages: ``_prepare_messages`` output (conversation_local view)
            tools: Tool definitions handed to the provider
            response_content: Response text (None if error/cancelled)
            cancelled: Whether the request was cancelled
            error: Error message if the request failed
            duration: Request duration in seconds
        """
        try:
            if not self.raw_conversations_dir:
                return
            raw_file = (
                Path(self.raw_conversations_dir)
                / f"{self.current_session_id}_raw.jsonl"
            )
            will_rotate = False
            if self._raw_max_file_bytes > 0:
                try:
                    will_rotate = (
                        raw_file.exists()
                        and raw_file.stat().st_size >= self._raw_max_file_bytes
                    )
                except OSError:
                    pass

            local_messages = [
                LocalMessage(
                    role=str(m.get("role", "")),
                    content=redact_media_data(m.get("content", "")),
                    metadata={
                        k: v for k, v in m.items() if k not in ("role", "content")
                    },
                )
                for m in messages
            ]
            full_local_messages = copy.deepcopy(local_messages)
            conversation_local_previous_turn_id: Optional[str] = None
            if (
                self._last_raw_log_session_id == self.current_session_id
                and not will_rotate
                and self._last_raw_log_turn_id
                and len(local_messages) >= len(self._last_raw_local_messages)
                and local_messages[: len(self._last_raw_local_messages)]
                == self._last_raw_local_messages
            ):
                conversation_local_previous_turn_id = self._last_raw_log_turn_id
                local_messages = local_messages[len(self._last_raw_local_messages) :]

            # Snapshot the provider's redacted request so later calls cannot
            # rewrite history.
            wire_request: Optional[Dict[str, Any]] = None
            wire_provider = ""
            if self._provider is not None:
                payload = getattr(self._provider, "last_request_payload", None)
                if payload is not None:
                    try:
                        wire_request = redact_media_data(copy.deepcopy(payload))
                    except Exception:
                        wire_request = None
                wire_provider = getattr(self._provider, "_provider_name", "") or str(
                    getattr(self._provider, "provider_type", "")
                )
            full_wire_request = copy.deepcopy(wire_request)
            wire_request_previous_turn_id: Optional[str] = None
            if (
                wire_request is not None
                and isinstance(self._last_raw_wire_request, dict)
                and self._last_raw_log_session_id == self.current_session_id
                and not will_rotate
                and self._last_raw_log_turn_id
                and wire_provider == self._last_raw_wire_provider
            ):
                wire_request, compacted = _compact_wire_request_history(
                    wire_request, self._last_raw_wire_request
                )
                if compacted:
                    wire_request_previous_turn_id = self._last_raw_log_turn_id

            interaction = RawInteraction(
                turn_id=self.last_turn_id or str(uuid.uuid4()),
                continuation_of=self._current_parent_turn_id,
                timestamp=utc_stamp(),
                session_id=self.current_session_id or "",
                duration_s=round(duration, 3),
                cancelled=cancelled,
                error=error,
                profile=ProfileSnapshot(
                    provider=self._profile.provider if self._profile else "unknown",
                    model=self.model or "",
                    base_url=(
                        getattr(self._profile, "base_url", "") if self._profile else ""
                    ),
                    streaming=self.enable_streaming,
                ),
                request=RawRequest(
                    conversation_local=local_messages,
                    conversation_local_previous_turn_id=(
                        conversation_local_previous_turn_id
                    ),
                    wire_request=wire_request,
                    wire_request_previous_turn_id=wire_request_previous_turn_id,
                    wire_provider=wire_provider,
                    tools=tools,
                ),
                response=RawResponse(
                    content=response_content,
                    token_usage=dict(self.last_token_usage or {}),
                    tool_calls=[
                        {"id": tc.id, "name": tc.name, "input": tc.input}
                        for tc in (self.last_tool_calls or [])
                    ],
                    stop_reason=self.last_stop_reason or "",
                    thinking=self.last_thinking_content,
                    raw_chunks=list(self.last_raw_chunks or []),
                ),
            )

            if (
                self.last_stop_reason == "tool_calls"
                and not self.last_tool_calls
                and not (response_content or "").strip()
            ):
                logger.warning(
                    "RAW_LOG_INCONSISTENT_TOOL_STOP: writing empty content and zero "
                    "tool_calls with stop_reason=tool_calls to raw transcript"
                )

            # Write to session-specific raw log file
            # Past the per-file cap, move the full file aside and start a fresh
            # chunk. The first record in the new chunk is a full snapshot so it
            # does not depend on a record in the previous chunk.
            if self._raw_max_file_bytes > 0:
                try:
                    if (
                        raw_file.exists()
                        and raw_file.stat().st_size >= self._raw_max_file_bytes
                    ):
                        self._rotate_raw_log(raw_file)
                        self._prune_raw_logs()
                except OSError as e:
                    logger.warning(
                        "Raw log rotation failed for session %s (%s); appending to the full file",
                        self.current_session_id,
                        e,
                    )

            with open(raw_file, "a") as f:
                f.write(json.dumps(interaction.to_dict(), default=str) + "\n")

            self._prune_raw_logs()
            if raw_file.exists():
                self._last_raw_log_session_id = self.current_session_id
                self._last_raw_log_turn_id = interaction.turn_id
                self._last_raw_local_messages = full_local_messages
                self._last_raw_wire_provider = wire_provider
                self._last_raw_wire_request = full_wire_request
            else:
                self._last_raw_log_session_id = None
                self._last_raw_log_turn_id = None
                self._last_raw_local_messages = []
                self._last_raw_wire_provider = ""
                self._last_raw_wire_request = None

        except Exception as e:
            logger.warning(f"Failed to log raw interaction: {e}")

    def _rotate_raw_log(self, raw_file: Path) -> None:
        """Move a full raw log aside as ``<session>.<n>_raw.jsonl`` (n counts up).

        The active file keeps its ``<session>_raw.jsonl`` name, so anything
        tailing it sees the newest entries, and the ``*_raw.jsonl`` glob used
        by the prune and the viewers still matches every chunk.
        """
        stem = raw_file.name.removesuffix("_raw.jsonl")
        chunk = re.compile(rf"{re.escape(stem)}\.(\d+)_raw\.jsonl")
        taken = [
            int(m[1]) for f in raw_file.parent.iterdir() if (m := chunk.fullmatch(f.name))
        ]
        target = raw_file.with_name(f"{stem}.{max(taken, default=0) + 1}_raw.jsonl")
        raw_file.rename(target)
        logger.info(
            "Raw log for session %s reached the per-file cap (%d MB); rotated to %s",
            self.current_session_id,
            self._raw_max_file_bytes // (1024 * 1024),
            target.name,
        )

    def _prune_raw_logs(self) -> None:
        """Keep raw-conversations across all project folders under the cap.

        Deletes oldest ``*_raw.jsonl`` files (by mtime) across the projects
        data directory until the total is under ``self._raw_max_total_bytes``.
        No-op when the cap is 0 or the data directory is unset/missing.
        Best-effort: never raises into callers.
        """
        try:
            if not self.raw_conversations_dir or self._raw_max_total_bytes <= 0:
                return
            d = Path(self.raw_conversations_dir)
            nested_raw_dir = d.name == "raw" and d.parent.name == "conversations"
            projects_dir = d.parents[2] if nested_raw_dir else d
            if not projects_dir.is_dir():
                return
            files = []
            total = 0
            for f in projects_dir.rglob("*_raw.jsonl"):
                if nested_raw_dir and not (
                    f.parent.name == "raw" and f.parent.parent.name == "conversations"
                ):
                    continue
                try:
                    st = f.stat()
                except OSError:
                    continue
                files.append((st.st_mtime, st.st_size, f))
                total += st.st_size
            if total <= self._raw_max_total_bytes:
                return
            # Oldest first; delete until under the ceiling.
            files.sort(key=lambda t: t[0])
            removed = 0
            for _mtime, size, f in files:
                if total <= self._raw_max_total_bytes:
                    break
                try:
                    f.unlink()
                    total -= size
                    removed += 1
                except OSError:
                    continue
            if removed:
                logger.info(
                    "Raw log retention: pruned %d oldest session file(s) "
                    "across project folders to stay under %d MB total",
                    removed,
                    self._raw_max_total_bytes // (1024 * 1024),
                )
        except Exception as e:  # never let retention break the service
            logger.debug(f"Raw log prune skipped: {e}")

    def has_pending_tool_calls(self) -> bool:
        """Check if there are pending tool calls from last response.

        Returns:
            True if there are pending tool calls to execute
        """
        return bool(self.last_tool_calls)

    def get_last_tool_calls(self) -> list:
        """Get tool calls from the last API response.

        Returns:
            List of ToolUseContent objects from last response
        """
        return self.last_tool_calls

    def get_last_provider_reasoning(self) -> Optional[Dict[str, Any]]:
        """Get the provider-native reasoning artifacts from the last response.

        Returns:
            {"provider", "model", "items"} or None when the response had none.
        """
        return self.last_provider_reasoning

    def format_tool_result(
        self, tool_id: str, result: Any, is_error: bool = False
    ) -> Dict[str, Any]:
        """Format tool result for conversation continuation.

        Creates an OpenAI-compatible tool result message format.

        Args:
            tool_id: ID of the tool call this is responding to
            result: Result from tool execution
            is_error: Whether the result is an error

        Returns:
            Dict with role and content for conversation
        """
        import json as json_module

        content = result if isinstance(result, str) else json_module.dumps(result)

        if is_error:
            content = f"Error: {content}"

        return {
            "role": "tool",
            "tool_call_id": tool_id,
            "content": content,
        }
