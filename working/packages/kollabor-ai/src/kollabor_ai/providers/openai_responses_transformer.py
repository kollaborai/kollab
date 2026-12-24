"""
Response transformer for OpenAI Responses API.

Converts OpenAI Responses API format to unified response format.
Handles both complete responses and streaming SSE events.

Responses API format:
- Input: 'input' field, 'instructions' parameter
- Output: 'output' array with items (message, function_call, reasoning)
- Streaming: SSE events (response.started, output_item.added, content_block.delta, response.done)
"""

import copy
import json
import logging
from typing import Any, Dict, List, Optional

from ..generated_image_artifacts import (
    GeneratedImageArtifactError,
    GeneratedImageArtifactStore,
    redact_generated_image_data,
)
from .errors import ProviderError
from .models import (
    ContentBlock,
    GeneratedImageContent,
    ImageGenerationDelta,
    ProviderType,
    StreamingResponse,
    TextContent,
    TextDelta,
    ThinkingContent,
    ThinkingDelta,
    ToolCallDelta,
    ToolUseContent,
    UnifiedResponse,
    UsageInfo,
)

logger = logging.getLogger(__name__)


class OpenAIResponsesTransformer:
    """
    Transforms OpenAI Responses API responses to unified format.

    Handles both complete responses and streaming SSE events.
    Converts Responses API's item-based format to unified content blocks.

    Response format:
    {
        "id": "resp_001",
        "output": [
            {"type": "message", "content": [{"type": "text", "text": "..."}]},
            {"type": "function_call", "call_id": "...", "function": "...", "arguments": "{}"},
            {"type": "reasoning", "content": [{"type": "text", "text": "..."}]}
        ],
        "usage": {"input_tokens": N, "output_tokens": N}
    }

    Streaming events:
    - response.started: Initial metadata
    - response.output_item.added: New item in output array
    - response.output_item.done: Item completion
    - response.done: Final response with usage
    """

    @staticmethod
    def _usage_info(usage_dict: Optional[Dict[str, Any]]) -> UsageInfo:
        """Normalize Responses usage, including prompt-cache accounting.

        The public Responses API reports cache counters in
        ``input_tokens_details``.  The OAuth/Codex transport has also
        returned the Chat Completions-shaped ``prompt_tokens_details`` in
        some responses, so accept that shape without changing the request
        contract.  The top-level aliases keep telemetry useful for proxies
        that flatten provider usage fields.
        """
        usage = usage_dict or {}
        details = (
            usage.get("input_tokens_details")
            or usage.get("prompt_tokens_details")
            or {}
        )
        if not isinstance(details, dict):
            details = {}

        prompt_tokens = usage.get("input_tokens", usage.get("prompt_tokens", 0)) or 0
        completion_tokens = (
            usage.get("output_tokens", usage.get("completion_tokens", 0)) or 0
        )
        cached_tokens = (
            details.get("cached_tokens", 0)
            or usage.get("cache_read_input_tokens", usage.get("cache_read_tokens", 0))
            or 0
        )
        cache_write_tokens = (
            details.get("cache_write_tokens", 0)
            or usage.get(
                "cache_creation_input_tokens", usage.get("cache_creation_tokens", 0)
            )
            or 0
        )
        total_tokens = usage.get("total_tokens") or prompt_tokens + completion_tokens

        return UsageInfo(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            prompt_tokens_known=any(usage.get(k) is not None for k in ("input_tokens", "prompt_tokens")),
            completion_tokens_known=any(usage.get(k) is not None for k in ("output_tokens", "completion_tokens")),
            total_tokens=total_tokens,
            cache_creation_tokens=cache_write_tokens,
            cache_read_tokens=cached_tokens,
        )

    @staticmethod
    def transform_response(
        response: Dict[str, Any],
        model: str,
        artifact_store: Optional[GeneratedImageArtifactStore] = None,
    ) -> UnifiedResponse:
        """
        Transform complete OpenAI Responses API response to unified format.

        Args:
            response: Raw Responses API response dict
            model: Model name

        Returns:
            UnifiedResponse with all content blocks

        Raises:
            ValueError: If response is invalid or output is empty

        Example response:
        {
            "id": "resp_001",
            "object": "response",
            "model": "gpt-5.4",
            "output": [
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "text", "text": "Hello"}]
                }
            ],
            "usage": {"input_tokens": 10, "output_tokens": 5}
        }
        """
        if not response or "output" not in response:
            logger.warning(
                "Responses API response missing output field, "
                f"keys={list(response.keys()) if response else 'None'}, "
                f"status={response.get('status', 'unknown') if response else 'N/A'}"
            )
            # Return empty text response instead of crashing
            usage = UsageInfo(prompt_tokens=0, completion_tokens=0, total_tokens=0,
                              prompt_tokens_known=False, completion_tokens_known=False)
            return UnifiedResponse(
                content=[TextContent(text="")],
                usage=usage,
                model=model,
                provider=ProviderType.OPENAI_RESPONSES,
                finish_reason=OpenAIResponsesTransformer._stop_reason(
                    response, response.get("status") if response else None
                ),
                raw_response=redact_generated_image_data(response),
            )

        output_items = response.get("output", [])
        if not output_items:
            logger.warning(
                "Responses API returned empty output array, "
                f"status={response.get('status', 'unknown')}, "
                f"id={response.get('id', 'unknown')}"
            )
            # Return empty text response instead of crashing
            usage = OpenAIResponsesTransformer._usage_info(response.get("usage"))
            return UnifiedResponse(
                content=[TextContent(text="")],
                usage=usage,
                model=model,
                provider=ProviderType.OPENAI_RESPONSES,
                finish_reason=OpenAIResponsesTransformer._stop_reason(
                    response, response.get("status")
                ),
                raw_response=redact_generated_image_data(response),
            )

        # Responses can repeat one completed image item across output events.
        # Merge those copies before touching the artifact store so one logical
        # provider item produces exactly one private artifact.
        merged_image_items: Dict[str, Dict[str, Any]] = {}
        for item in output_items:
            if item.get("type") != "image_generation_call":
                continue
            item_id = item.get("id")
            if not isinstance(item_id, str) or not item_id:
                raise ProviderError(
                    "image generation item is missing its provider id",
                    provider="openai_responses",
                    error_code="image_generation_missing_id",
                )
            existing = merged_image_items.get(item_id)
            if existing is None:
                merged_image_items[item_id] = copy.deepcopy(item)
                continue
            existing_result = existing.get("result")
            incoming_result = item.get("result")
            if (
                existing_result
                and incoming_result
                and existing_result != incoming_result
            ):
                raise ProviderError(
                    "conflicting payloads received for one image generation item",
                    provider="openai_responses",
                    error_code="image_generation_conflict",
                )
            for key, value in item.items():
                if key not in existing or existing.get(key) in (None, "", []):
                    existing[key] = copy.deepcopy(value)

        content_blocks: List[ContentBlock] = []
        transformed_image_ids: set[str] = set()

        # Process each output item
        for item in output_items:
            item_type = item.get("type")

            # Message item -> TextContent
            if item_type == "message":
                content_blocks.extend(
                    OpenAIResponsesTransformer._transform_message_item(item)
                )

            # Function call item -> ToolUseContent
            elif item_type == "function_call":
                content_blocks.append(
                    OpenAIResponsesTransformer._transform_function_call_item(item)
                )

            # Reasoning item -> ThinkingContent
            elif item_type == "reasoning":
                content_blocks.append(
                    OpenAIResponsesTransformer._transform_reasoning_item(item)
                )

            # Hosted image-generation item -> private managed artifact
            elif item_type == "image_generation_call":
                item_id = item.get("id")
                if item_id in transformed_image_ids:
                    continue
                transformed_image_ids.add(item_id)
                image_content = (
                    OpenAIResponsesTransformer._transform_image_generation_item(
                        merged_image_items[item_id], artifact_store
                    )
                )
                if image_content is not None:
                    content_blocks.append(image_content)

            else:
                logger.warning(f"Unknown output item type: {item_type}")

        if not content_blocks:
            content_blocks.append(TextContent(text=""))

        # Extract usage, including cache reads and writes.
        usage = OpenAIResponsesTransformer._usage_info(response.get("usage"))

        return UnifiedResponse(
            content=content_blocks,
            usage=usage,
            model=model,
            provider=ProviderType.OPENAI_RESPONSES,
            finish_reason=OpenAIResponsesTransformer._stop_reason(
                response, response.get("status")
            ),
            raw_response=redact_generated_image_data(response),
            provider_reasoning=OpenAIResponsesTransformer.provider_reasoning(
                output_items, model
            ),
        )

    @staticmethod
    def provider_reasoning(output: List[Any], model: str) -> Optional[Dict[str, Any]]:
        """Reasoning artifacts the next request must carry (the shared contract).

        Reasoning items keep the fields the Codex CLI re-sends (id, summary,
        encrypted_content); the assistant message ``phase`` rides along because
        the Responses docs require it back when assistant history is replayed.
        """
        items: List[Dict[str, Any]] = []
        phase: Optional[str] = None
        for item in output:
            if not isinstance(item, dict):
                continue
            if item.get("type") == "reasoning" and (
                item.get("encrypted_content") or item.get("id")
            ):
                items.append(
                    {
                        "type": "reasoning",
                        "summary": item.get("summary") or [],
                        **{
                            key: item[key]
                            for key in ("id", "encrypted_content")
                            if item.get(key)
                        },
                    }
                )
            elif item.get("type") == "message" and item.get("phase"):
                phase = item["phase"]
        if not items and not phase:
            return None
        result: Dict[str, Any] = {
            "provider": ProviderType.OPENAI_RESPONSES.value,
            "model": model,
            "items": items,
        }
        if phase:
            result["phase"] = phase
        return result

    # Terminal events. response.incomplete (token cap or filter) still carries
    # the partial output, the usage and incomplete_details.
    FINAL_EVENTS = ("response.done", "response.completed", "response.incomplete")

    @staticmethod
    def _stop_reason(
        response: Optional[Dict[str, Any]], default: Optional[str] = None
    ) -> Optional[str]:
        """Map a token-cap stop (incomplete, max_output_tokens) to "length".

        auto-continue keys off "length" and INCONSISTENT_TOOL_STOP off "tool_calls"
        (a function_call in the output); any other stop keeps ``default``.
        """
        response = response or {}
        details = response.get("incomplete_details") or {}
        if details.get("reason") == "max_output_tokens":
            return "length"
        output = response.get("output")
        if isinstance(output, list) and any(
            isinstance(item, dict) and item.get("type") == "function_call"
            for item in output
        ):
            return "tool_calls"
        return default

    @staticmethod
    def _transform_image_generation_item(
        item: Dict[str, Any],
        artifact_store: Optional[GeneratedImageArtifactStore],
    ) -> Optional[GeneratedImageContent | TextContent]:
        """Persist a completed hosted image without returning its bytes."""
        result = item.get("result")
        if not result and item.get("status") == "failed":
            # The service says this image failed: say so and keep the rest of the
            # reply. Raising threw away its text and every other image with it.
            return TextContent(text="Image generation failed.")
        if not result:
            raise ProviderError(
                "image generation completed without image data",
                provider="openai_responses",
                error_code="image_artifact_persistence_failed",
            )
        if artifact_store is None:
            raise ProviderError(
                "image generation completed without artifact storage",
                provider="openai_responses",
                error_code="image_artifact_persistence_failed",
            )
        try:
            return artifact_store.write_base64(
                result,
                revised_prompt=item.get("revised_prompt"),
                provider_reference=item.get("id"),
            )
        except GeneratedImageArtifactError as exc:
            raise ProviderError(
                "image generation completed but the artifact could not be persisted",
                provider="openai_responses",
                error_code="image_artifact_persistence_failed",
                original_error=exc,
            ) from exc

    @staticmethod
    def _transform_message_item(item: Dict[str, Any]) -> List[TextContent]:
        """
        Transform message item to TextContent blocks.

        Args:
            item: Message item dict

        Returns:
            List of TextContent blocks (concatenated if multiple)
        """
        content_array = item.get("content", [])

        # Concatenate multiple text blocks into one
        # Handles both standard "text" and codex "output_text" types
        text_parts = []
        for content_block in content_array:
            if content_block.get("type") in ("text", "output_text"):
                text_parts.append(content_block.get("text", ""))

        combined_text = "".join(text_parts)

        # Always return at least one TextContent block, even if empty
        # This ensures UnifiedResponse validation passes
        return [TextContent(text=combined_text)]

    @staticmethod
    def _transform_function_call_item(item: Dict[str, Any]) -> ToolUseContent:
        """
        Transform function_call item to ToolUseContent.

        Args:
            item: Function call item dict

        Returns:
            ToolUseContent block
        """
        call_id = item.get("call_id", "")
        function_name = item.get("name", "") or item.get("function", "")
        arguments_str = item.get("arguments", "{}")

        # Parse JSON arguments
        try:
            arguments = json.loads(arguments_str) if arguments_str else {}
        except json.JSONDecodeError:
            logger.warning(f"Failed to parse function call arguments: {arguments_str}")
            arguments = {}

        return ToolUseContent(
            id=call_id,
            name=function_name,
            input=arguments,
        )

    @staticmethod
    def _transform_reasoning_item(item: Dict[str, Any]) -> ThinkingContent:
        """
        Transform reasoning item to ThinkingContent.

        Args:
            item: Reasoning item dict

        Returns:
            ThinkingContent block
        """
        content_array = item.get("content", [])
        text_parts = []

        for content_block in content_array:
            if content_block.get("type") == "text":
                text_parts.append(content_block.get("text", ""))

        combined_thinking = "".join(text_parts)

        return ThinkingContent(thinking=combined_thinking)

    @staticmethod
    def transform_streaming_chunk(
        chunk: Dict[str, Any], model: str
    ) -> Optional[StreamingResponse]:
        """
        Transform OpenAI Responses API streaming chunk to unified format.

        Args:
            chunk: Raw SSE event dict
            model: Model name

        Returns:
            StreamingResponse or None if chunk has no actionable content

        Events:
        - response.started: Metadata only, returns None
        - response.output_item.added: New item (may have partial content)
        - response.output_item.done: Item completion
        - response.done: Final response with usage

        Example chunks:
        {
            "event": "response.output_item.added",
            "item": {"type": "message", "content": [{"type": "text", "text": "Hello"}]}
        }
        {
            "event": "response.done",
            "response": {"id": "resp_001", "usage": {...}}
        }
        """
        if not chunk:
            return None

        event_type = chunk.get("event")

        # response.started - metadata only
        if event_type == "response.started":
            return None

        # response.done - final chunk with usage
        if event_type in OpenAIResponsesTransformer.FINAL_EVENTS:
            response_data = chunk.get("response", {})
            usage = OpenAIResponsesTransformer._usage_info(response_data.get("usage"))

            return StreamingResponse(
                delta=TextDelta(content=""),
                usage=usage,
                is_final=True,
                finish_reason=OpenAIResponsesTransformer._stop_reason(response_data),
                raw_chunk=redact_generated_image_data(chunk),
            )

        if isinstance(event_type, str) and event_type.startswith(
            "response.image_generation_call."
        ):
            status = event_type.rsplit(".", 1)[-1]
            if status not in {"in_progress", "generating", "completed", "failed"}:
                return None
            payload = chunk.get("item") or chunk.get("response") or chunk
            if not isinstance(payload, dict):
                payload = {}
            return StreamingResponse(
                delta=ImageGenerationDelta(
                    status=status,
                    provider_reference=payload.get("id"),
                ),
                is_final=False,
                raw_chunk=redact_generated_image_data(chunk),
            )

        # output_item events
        if event_type in ("response.output_item.added", "response.output_item.done"):
            item = chunk.get("item", {})
            item_type = item.get("type")

            if item_type == "image_generation_call":
                status = "completed" if event_type.endswith("done") else "in_progress"
                return StreamingResponse(
                    delta=ImageGenerationDelta(
                        status=status,
                        provider_reference=item.get("id"),
                    ),
                    is_final=False,
                    raw_chunk=redact_generated_image_data(chunk),
                )

            # Message item -> text delta
            if item_type == "message":
                content_array = item.get("content", [])
                text_parts = []

                for content_block in content_array:
                    if content_block.get("type") == "text":
                        text_parts.append(content_block.get("text", ""))

                combined_text = "".join(text_parts)

                if combined_text:
                    return StreamingResponse(
                        delta=TextDelta(content=combined_text),
                        is_final=False,
                        raw_chunk=chunk,
                    )

            # Function call item -> tool call delta
            elif item_type == "function_call":
                call_id = item.get("call_id", "")
                function_name = item.get("name", "") or item.get("function", "")
                arguments_str = item.get("arguments", "")

                return StreamingResponse(
                    delta=ToolCallDelta(
                        tool_call_id=call_id,
                        tool_name=function_name,
                        tool_arguments_delta=arguments_str,
                    ),
                    is_final=False,
                    raw_chunk=chunk,
                )

            # Reasoning item -> thinking delta
            elif item_type == "reasoning":
                content_array = item.get("content", [])
                text_parts = []

                for content_block in content_array:
                    if content_block.get("type") == "text":
                        text_parts.append(content_block.get("text", ""))

                combined_thinking = "".join(text_parts)

                if combined_thinking:
                    return StreamingResponse(
                        delta=ThinkingDelta(content=combined_thinking),
                        is_final=False,
                        raw_chunk=chunk,
                    )

        # Unknown event type
        return None
