"""MCP audio must not appear in provider request snapshots or errors."""

from kollabor_ai.message_content import redact_error_media, redact_media_data
from kollabor_ai.providers.models import OpenAIResponsesConfig
from kollabor_ai.providers.openai_responses_provider import OpenAIResponsesProvider


def test_audio_payloads_and_errors_are_redacted_without_mutation():
    encoded = "c3ludGhldGljLWF1ZGlv"
    url = f"data:audio/wav;base64,{encoded}"
    payload = {"type": "function_call_output", "output": [
        {"type": "input_audio", "audio_url": url},
        {"type": "audio", "mimeType": "audio/wav", "data": encoded},
    ]}
    redacted = redact_media_data(payload)
    assert encoded not in str(redacted)
    assert payload["output"][0]["audio_url"] == url
    assert encoded not in str(redact_error_media(f"bad request: {url}"))

    provider = OpenAIResponsesProvider(OpenAIResponsesConfig(api_key="test", model="gpt-5.4"))
    provider.last_request_payload = payload
    assert encoded not in str(provider.last_request_payload)
