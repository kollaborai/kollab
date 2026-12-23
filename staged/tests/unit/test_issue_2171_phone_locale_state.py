"""A Send Now batch keeps each phone turn's locale line through the state service (#2171)."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

from kollabor.state.local import LocalStateService

TOKYO_LINE = "The user is on their phone: time zone Asia/Tokyo, language ja-JP."


def test_forced_batch_forwards_each_item_prompt_context():
    service = LocalStateService.__new__(LocalStateService)

    async def submit_forced_human_batch(*, count, expected_active_request_ids, submit_one):
        return [await submit_one(index, object(), object()) for index in range(count)]

    service._llm_service = SimpleNamespace(submit_forced_human_batch=submit_forced_human_batch)
    service.send_message = AsyncMock(return_value={"accepted": True})

    asyncio.run(
        service.send_message_batch(
            [
                {"content": "from phone", "request_id": "r1", "prompt_context": TOKYO_LINE},
                {"content": "from computer", "request_id": "r2"},
            ],
            expected_active_request_ids=(),
        )
    )

    sent = [call.kwargs.get("prompt_context") for call in service.send_message.await_args_list]
    assert sent == [TOKYO_LINE, None]
