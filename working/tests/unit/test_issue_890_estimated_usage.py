import pytest

from tests.unit.test_ghost_response import NoUsageProvider, make_service


@pytest.mark.asyncio
async def test_stream_estimates_do_not_claim_provider_counts_are_known():
    service = make_service()
    service._provider = NoUsageProvider()
    await service._call_provider_stream([{"role": "user", "content": "estimate this"}], tools=[])
    assert service.last_token_usage["prompt_tokens_known"] is False
    assert service.last_token_usage["completion_tokens_known"] is False
