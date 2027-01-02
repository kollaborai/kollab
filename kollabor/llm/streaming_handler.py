"""Streaming response handling for Kollab LLM service.

Handles streaming chunk processing, thinking content display,
and LLM API call orchestration. Extracted from LLMService as part of
the llm_service.py decomposition (Phase B).

Phase 8A: Thinking parsing and display delegated to kollabor_ai and kollabor_tui.
"""

import asyncio
import logging
from contextlib import AsyncExitStack
from typing import Any, Callable, List, Optional

# Delegated thinking parsing (kollabor_ai)
from kollabor_ai.streaming_thinking_parser import (
    StreamingThinkingParser,
)
from kollabor_tui.display_tap import publish_semantic
from kollabor_tui.status.core_widgets import get_token_io_state

# Delegated thinking display formatting (kollabor_tui)
from kollabor_tui.thinking_display import ThinkingDisplayFormatter

from .voice_turn import voice_provider, voice_turn_settings

logger = logging.getLogger(__name__)


class StreamingHandler:
    """Handles streaming LLM responses and thinking content display.

    Responsibilities:
    - Process streaming chunks from LLM API
    - Parse and display thinking content (delegated to kollabor_ai + kollabor_tui)
    - Stream response content to message renderer
    - Orchestrate LLM API calls via APICommunicationService
    - Clean up streaming state after completion/error
    """

    def __init__(
        self,
        api_service,
        message_display_service,
        renderer,
        *,
        origin_context=None,
        profile_manager=None,
        listening: Callable[[], bool] = lambda: False,
    ):
        """Initialize the streaming handler.

        Args:
            api_service: APICommunicationService for making LLM API calls
            message_display_service: MessageDisplayService for streaming output
            renderer: TerminalRenderer for thinking display updates
            origin_context: Callable returning the running turn's origin context;
                a validated voice turn gets its voice settings for these calls only
            profile_manager: Callable returning the ProfileManager (voice profile lookup)
            listening: Whether the user listens (voice mode): a lone period then says nothing
        """
        self._listening = listening
        self._origin_context = origin_context
        self._profile_manager = profile_manager
        self.api_service = api_service
        self.message_display_service = message_display_service
        self.renderer = renderer

        # Streaming state (delegates to kollabor_ai + kollabor_tui)
        self._thinking_parser = StreamingThinkingParser()
        self._thinking_formatter = ThinkingDisplayFormatter()
        self._response_started = False

        # Buffer for streaming chunks — displayed in thinking area as preview,
        # then flushed via display_complete_response when streaming ends.
        self._streaming_buffer: str = ""
        self._display_stream_buffer: str = ""
        # The text on screen when a Stop cancelled the call. cleanup() blanks
        # the buffer in the same finally, so the cancel path copies it here
        # for the queue processor to take.
        self._interrupted_text: str = ""

    async def call_llm(
        self,
        conversation_history,
        native_tools: Optional[List[dict]],
        mcp_discovery_complete: asyncio.Event,
        is_cancelled_fn: Callable[[], bool],
        turn_id: Optional[str] = None,
        parent_turn_id: Optional[str] = None,
        native_tools_provider: Optional[Callable[[], Optional[List[dict]]]] = None,
        **provider_kwargs: Any,
    ) -> str:
        """Make API call to LLM using APICommunicationService.

        Args:
            conversation_history: Current conversation history
            native_tools: Native tool definitions for function calling (or None)
            mcp_discovery_complete: Event signaling MCP discovery is done
            is_cancelled_fn: Callable that returns True if request is cancelled
            turn_id: Optional explicit raw-log turn id (see api_service.call_llm)
            parent_turn_id: Optional. Set on follow-up calls so the raw log
                links a truncated-and-continued response back to the turn
                that started it.
            native_tools_provider: Optional callback used to fetch the current
                native tools after MCP discovery completes. This avoids using
                a pre-discovery snapshot on the first request.
            **provider_kwargs: Provider-native request options forwarded to
                APICommunicationService (for example, Responses API cache
                controls or response continuity identifiers).

        Returns:
            LLM response string

        Raises:
            asyncio.CancelledError: If request was cancelled by user
        """
        # Reset streaming state for new request (delegates to packages)
        self._thinking_parser.reset()
        self._thinking_formatter.reset()
        self._response_started = False
        self._interrupted_text = ""

        # Check for cancellation before starting
        if is_cancelled_fn():
            logger.info("API call cancelled before starting")
            raise asyncio.CancelledError("Request cancelled by user")

        # Wait for MCP discovery to complete (prevent race condition on first call)
        try:
            await asyncio.wait_for(mcp_discovery_complete.wait(), timeout=5.0)
        except asyncio.TimeoutError:
            logger.warning(
                "MCP discovery did not complete within 5 seconds - "
                "proceeding with available tools (MCP tools may not be available)"
            )

        # MCP discovery can replace the tool list while the request waits.
        # Re-read it now instead of sending the snapshot captured by the
        # coordinator before discovery started.
        if native_tools_provider is not None:
            native_tools = native_tools_provider()

        # Delegate to API communication service
        try:
            async with AsyncExitStack() as stack:
                voice = (
                    voice_turn_settings(self._origin_context())
                    if self._origin_context is not None
                    else None
                )
                if voice is not None:
                    await stack.enter_async_context(
                        voice_provider(
                            self.api_service,
                            self._profile_manager() if self._profile_manager else None,
                            voice,
                        )
                    )
                return await self.api_service.call_llm(  # type: ignore[no-any-return]
                    conversation_history=conversation_history,
                    streaming_callback=self.handle_chunk,
                    tools=native_tools,
                    on_rate_limit=self._on_rate_limit,
                    turn_id=turn_id,
                    parent_turn_id=parent_turn_id,
                    **provider_kwargs,
                )
        except asyncio.CancelledError:
            logger.info("LLM API call was cancelled")
            self._interrupted_text = self._display_stream_buffer
            raise
        except Exception as e:
            logger.error(f"LLM API call failed: {type(e).__name__}: {e}")
            raise
        finally:
            self.cleanup()

    def take_interrupted_text(self) -> str:
        """Return the text a Stop cut off, once, and forget it."""
        text, self._interrupted_text = self._interrupted_text, ""
        return text

    async def handle_chunk(self, chunk: str) -> None:
        """Handle streaming content chunk from API.

        Args:
            chunk: Content chunk from streaming API response
        """
        # Delegate to kollabor_ai StreamingThinkingParser
        result = self._thinking_parser.parse_chunk(chunk)

        # Stream response content chunks
        for content in result.response_content:
            self._stream_response_chunk(content)

        # Display thinking content (delegated to kollabor_tui)
        if result.thinking_content:
            publish_semantic(self.renderer, "thinking", text=result.thinking_content)
            display_text = self._thinking_formatter.format(
                result.thinking_content, final=result.thinking_complete
            )
            if display_text:
                self.renderer.update_thinking(True, display_text)

        # Handle thinking complete state (switch to receiving mode)
        if result.thinking_complete:
            self.renderer.update_thinking(True, "Receiving...")

    def cleanup(self) -> None:
        """Clean up streaming state after request completion or failure.

        This ensures streaming state is properly reset even if errors occur.
        Called from finally block so it runs on success, error, and cancel.
        """
        self._thinking_parser.reset()
        self._thinking_formatter.reset()
        self._response_started = False
        self._streaming_buffer = ""
        self._display_stream_buffer = ""

        # End streaming session in message display service if active
        if self.message_display_service.is_streaming_active():
            self.message_display_service.end_streaming_response()

        # Clear "Receiving..." from thinking bar to prevent stale display
        self.renderer.update_thinking(False)

        logger.debug("Cleaned up streaming state")

    async def _on_rate_limit(self, attempt: int, max_retries: int, delay: int) -> None:
        msg = f"rate limited (attempt {attempt}/{max_retries}) — retrying in {delay}s"
        self.renderer.message_coordinator.display_message_sequence(
            [("system", msg, {"display_type": "warning"})]
        )

    def _stream_response_chunk(self, chunk: str) -> None:
        """Buffer a streaming chunk and update the thinking area preview.

        Chunks are accumulated in _streaming_buffer instead of writing directly
        to the terminal. The thinking area shows a scrolling preview of the last
        few words as they arrive. When streaming ends, display_complete_response
        renders the full buffered content through the normal render path.

        Args:
            chunk: Response content chunk to buffer
        """
        # Handle empty chunks gracefully. Keep chunks that contain newlines
        # since they complete lines in the preview buffer.
        if not chunk or (not chunk.strip() and "\n" not in chunk and "\r" not in chunk):
            return

        # Structured mirror of the chunk for non-terminal attach clients

        # Initialize streaming response if this is the first chunk
        if not self._response_started:
            self.message_display_service.start_streaming_response()
            self._response_started = True
            # Start receiving mode for token I/O widget
            get_token_io_state().start_receiving()

        # Accumulate into buffer
        self._streaming_buffer += chunk
        from kollabor_ai.response_channels import display_stream_text

        visible = display_stream_text(self._streaming_buffer)
        if visible.strip() not in {"", "."} or not self._listening():
            if visible.startswith(self._display_stream_buffer):
                delta = visible[len(self._display_stream_buffer):]
                if delta:
                    publish_semantic(self.renderer, "token", text=delta)
            self._display_stream_buffer = visible

        # Count tokens as they stream in (real-time, not fake animation)
        token_io = get_token_io_state()
        token_io.add_chunk(len(chunk))

        # Preview mode depends on tool calling style:
        # - Native tools (supports_tools=True): content stream is clean text,
        #   safe to show line-buffered preview in thinking box.
        # - Inline XML tools (supports_tools=False): response contains raw XML
        #   tool calls mixed with content. Don't preview — just show token count.
        profile = getattr(self.api_service, "_profile", None)
        native_tools = profile.get_supports_tools() if profile else True

        if native_tools:
            # Line-buffered preview: update on complete lines, show last 5.
            lines = visible.replace("\r\n", "\n").split("\n")
            complete_lines = lines[:-1]
            if not complete_lines:
                return
            preview = "\n".join(complete_lines[-5:])
            self.renderer.update_thinking(True, preview)
        else:
            # Inline XML mode: just show token counter, no content preview
            total = token_io.download_tokens
            self.renderer.update_thinking(True, f"Receiving... ({total} tokens)")
