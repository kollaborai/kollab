"""Regression coverage for OpenAI-compatible 429 quota classification."""

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from kollabor.llm.usage_limits import failure_kind
from kollabor_ai.providers.errors import RateLimitError, structured_error_info
from kollabor_ai.providers.registry import ProviderRegistry, create_config_from_profile


class _ErrorHandler(BaseHTTPRequestHandler):
    error_body: dict[str, object] = {}

    def log_message(self, *_args):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        data = json.dumps(self.error_body).encode()
        self.send_response(429)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def _call_custom_provider(error_body: dict[str, object]) -> Exception:
    class Handler(_ErrorHandler):
        pass

    Handler.error_body = error_body
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    async def call():
        provider = await ProviderRegistry.get_provider(
            create_config_from_profile(
                {
                    "name": "issue-2510",
                    "provider": "custom",
                    "model": "m",
                    "api_key": "not-a-real-key",
                    "base_url": f"http://127.0.0.1:{server.server_address[1]}/v1",
                    "max_tokens": 10,
                }
            )
        )
        await provider.call(messages=[{"role": "user", "content": "hi"}])

    try:
        with pytest.raises(Exception) as exc_info:
            asyncio.run(call())
        return exc_info.value
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def _kind(exc: Exception) -> str | None:
    info = structured_error_info(exc)
    return failure_kind(str(exc), type(exc).__name__, info.error_code)


def test_429_insufficient_quota_is_usage_and_not_retryable():
    exc = _call_custom_provider(
        {
            "error": {
                "message": "You exceeded your current quota, please check your plan and billing details.",
                "type": "insufficient_quota",
                "code": "insufficient_quota",
            }
        }
    )

    assert isinstance(exc, RateLimitError)
    assert _kind(exc) == "usage"
    assert structured_error_info(exc).retryable is False


@pytest.mark.parametrize(
    "error_body",
    [
        {"error": {"message": "Rate limit exceeded", "code": "rate_limit_exceeded"}},
        {"error": {"message": "Rate limit exceeded"}},
    ],
)
def test_429_rate_limits_remain_retryable(error_body):
    exc = _call_custom_provider(error_body)

    assert isinstance(exc, RateLimitError)
    assert _kind(exc) == "rate"
    assert structured_error_info(exc).retryable is True


def test_quota_code_survives_goal_image_diagnostics():
    """An image goal request keeps the quota code, so it is not retried as a rate limit."""
    from kollabor_ai.goal_image_scope import (
        goal_image_diagnostics_scope,
        goal_image_request_scope,
        goal_image_scope,
    )
    from kollabor_ai.providers.errors import map_http_status_error

    body = {"error": {"message": "You exceeded your current quota.", "code": "insufficient_quota"}}
    queue, api = object(), object()
    with goal_image_scope([{"type": "image"}], queue, api):
        with goal_image_request_scope(queue), goal_image_diagnostics_scope(api):
            exc = map_http_status_error(RuntimeError("429"), "custom", 429, {}, response_body=body)
            info = structured_error_info(exc)
    assert isinstance(exc, RateLimitError)
    assert info.error_code == "insufficient_quota"
    assert info.retryable is False
