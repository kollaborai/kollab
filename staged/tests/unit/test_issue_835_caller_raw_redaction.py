import json
import traceback
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import pytest

from kollabor_ai.api_communication_service import APICommunicationService
from kollabor_ai.providers.errors import InvalidRequestError, ProviderError
from kollabor_ai.providers.gemini_provider import GeminiProvider
from kollabor_ai.providers.models import GeminiConfig, ProviderType


class CustomFailure(RuntimeError):
    def __init__(self, code, detail):
        super().__init__(code, detail)
        self.detail = detail

    def __str__(self):
        return self.detail


@pytest.mark.asyncio
@pytest.mark.parametrize("streaming", [False, True])
@pytest.mark.parametrize("case", ["generic", "url", "custom", "cause", "typed", "safe"])
async def test_gemini_error_redaction_boundary(tmp_path, streaming, case):
    submitted = "AIza" + "A" * 35
    other = "AIza" + "B" * 35
    detail = (
        f"provider failed: https://example.invalid/?key={other}"
        if case == "url" else f"provider failed: {other}"
    )
    cause = ValueError(f"cause: {other}" if case in {"cause", "typed"} else "ordinary cause")
    if case == "custom":
        failure = CustomFailure(17, detail)
    elif case == "typed":
        failure = InvalidRequestError(detail, "gemini", error_code="invalid_request", safe_message=detail)
    else:
        failure = RuntimeError("provider failed: ordinary" if case in {"safe", "cause"} else detail)
    failure.__cause__ = cause
    config = MagicMock()
    config.get = lambda k, default=None: {
        "kollabor.llm.raw_log_max_file_mb": 0,
        "kollabor.llm.raw_log_max_total_mb": 0,
        "kollabor.llm.max_retries": 0,
        "kollabor.llm.enable_streaming": streaming,
    }.get(k, default)
    profile = MagicMock()
    profile.provider = "gemini"
    profile.name = "synthetic"
    profile.api_key = submitted
    profile.auth_type = "api_key"
    profile.get_provider.return_value = "gemini"
    profile.get_model.return_value = "gemini-test"
    profile.get_temperature.return_value = 0.7
    profile.get_max_tokens.return_value = 100
    profile.get_timeout.return_value = 30
    service = APICommunicationService(config, tmp_path, profile)
    service.current_session_id = "audit"
    service._initialized = True
    with patch("httpx.AsyncClient") as client:
        client.return_value = AsyncMock(
            post=AsyncMock(side_effect=failure), stream=Mock(side_effect=failure)
        )
        provider = GeminiProvider(GeminiConfig(
            provider=ProviderType.GEMINI, api_key=submitted, model="gemini-test"
        ))
        await provider.initialize()
        service._provider = provider
        try:
            await service.call_llm([{"role": "user", "content": "synthetic"}])
        except Exception as exc:
            rendered = "".join(traceback.format_exception(exc))
            caller_leaks = other in str(exc) or other in rendered
            if case == "safe":
                assert exc is failure
                assert exc.__cause__ is cause
            elif case == "typed":
                assert isinstance(exc, InvalidRequestError)
                assert exc.error_code == "invalid_request"
                assert other not in json.dumps(exc.to_dict())
            else:
                assert isinstance(exc, ProviderError)
            assert "provider failed:" in str(exc)
        else:
            pytest.fail("provider did not raise")
    record = json.loads((tmp_path / "audit_raw.jsonl").read_text())
    assert "provider failed:" in record["error"]
    assert (caller_leaks, other in record["error"]) == (False, False), (
        "synthetic key exposure in caller or raw error"
    )
