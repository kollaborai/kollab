"""OpenAI SDK rate-limit errors preserve insufficient-quota codes (#2510)."""

from __future__ import annotations

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from kollabor.llm.usage_limits import failure_kind
from kollabor_ai.providers.errors import RateLimitError, structured_error_info
from kollabor_ai.providers.models import OpenAIConfig
from kollabor_ai.providers.openai_provider import OpenAIProvider


def test_openai_call_classifies_insufficient_quota_as_usage() -> None:
    body = json.dumps(
        {
            "error": {
                "message": "You exceeded your current quota.",
                "type": "insufficient_quota",
                "code": "insufficient_quota",
            }
        }
    ).encode("utf-8")

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            self.send_response(429)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    try:
        provider = OpenAIProvider(
            OpenAIConfig(
                api_key="test-key",
                base_url=f"http://127.0.0.1:{server.server_port}/v1",
                model="test-model",
                timeout=5,
            )
        )

        async def call_provider() -> RateLimitError:
            await provider.initialize()
            try:
                with pytest.raises(RateLimitError) as raised:
                    await provider.call(
                        [{"role": "user", "content": "hello"}]
                    )
                return raised.value
            finally:
                await provider.shutdown()

        error = asyncio.run(call_provider())
    finally:
        server.shutdown()
        server.server_close()
        server_thread.join()

    info = structured_error_info(error)
    assert info.error_code == "insufficient_quota"
    assert info.retryable is False
    assert failure_kind(
        str(error), error_type=type(error).__name__, error_code=info.error_code
    ) == "usage"
