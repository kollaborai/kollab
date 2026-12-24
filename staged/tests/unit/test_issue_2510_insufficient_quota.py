"""Real custom-provider 429 responses preserve quota classification (#2510)."""

from __future__ import annotations

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from kollabor.llm.usage_limits import REASONS, failure_kind
from kollabor_ai.providers.custom_provider import CustomConfig, CustomProvider
from kollabor_ai.providers.errors import RateLimitError, structured_error_info


@pytest.mark.parametrize(
    ("error_body", "expected_code", "expected_kind"),
    [
        (
            {
                "error": {
                    "message": "You exceeded your current quota.",
                    "type": "insufficient_quota",
                    "code": "insufficient_quota",
                }
            },
            "insufficient_quota",
            "usage",
        ),
        (
            {
                "error": {
                    "message": "Too many requests.",
                    "type": "rate_limit_error",
                    "code": "rate_limit_exceeded",
                }
            },
            "rate_limit_exceeded",
            "rate",
        ),
        (
            {"error": {"message": "Too many requests.", "type": "rate_limit_error"}},
            "rate_limit_error",
            "rate",
        ),
    ],
)
def test_provider_call_preserves_429_code_for_usage_fallback(
    error_body: dict[str, object], expected_code: str, expected_kind: str
) -> None:
    response_body = json.dumps(error_body).encode("utf-8")

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            self.send_response(429)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(response_body)))
            self.end_headers()
            self.wfile.write(response_body)

        def log_message(self, *_args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    try:
        provider = CustomProvider(
            CustomConfig(
                api_key="test-key",
                base_url=f"http://127.0.0.1:{server.server_port}/v1",
                model="test-model",
            )
        )

        async def call_provider() -> RateLimitError:
            with pytest.raises(RateLimitError) as raised:
                await provider.call([{"role": "user", "content": "hello"}])
            return raised.value

        error = asyncio.run(call_provider())
    finally:
        server.shutdown()
        server.server_close()
        server_thread.join()

    info = structured_error_info(error)
    assert info.error_code == expected_code
    assert info.error_class == "rate_limit"
    assert info.retryable is (expected_kind != "usage")
    kind = failure_kind(
        str(error), error_type=type(error).__name__, error_code=info.error_code
    )
    assert kind == expected_kind
    assert REASONS[kind] == (
        "hit its usage limit" if expected_kind == "usage" else "is rate limited"
    )
