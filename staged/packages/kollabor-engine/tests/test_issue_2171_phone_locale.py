"""Phone locale is stored per link and added only to phone-originated turns (#2171)."""

from types import SimpleNamespace

import pytest
from kollabor_engine.phone_link import PhoneLink, normalize_phone_locale
from kollabor_engine.routes.messages import phone_locale_context_line
from kollabor_engine.session_context import SessionReadContext

PHONE_ID = "a" * 32


def make_phone_link(tmp_path):
    link = PhoneLink(SimpleNamespace(), directory=tmp_path)
    link.records[PHONE_ID] = {"key": "b" * 64}
    link._read_contexts[PHONE_ID] = SessionReadContext(owner_id="local", phone_id=PHONE_ID)
    link._persist = lambda: None
    return link


def test_engine_stores_and_updates_phone_locale_per_link(tmp_path):
    link = make_phone_link(tmp_path)

    link._update_phone_locale(PHONE_ID, {"timezone": "Asia/Tokyo", "language": "ja-JP"})
    assert link.records[PHONE_ID]["timezone"] == "Asia/Tokyo"
    assert link.records[PHONE_ID]["language"] == "ja-JP"

    link._update_phone_locale(PHONE_ID, {"timezone": "America/Denver", "language": "es-MX"})
    assert link.records[PHONE_ID]["timezone"] == "America/Denver"
    assert link.records[PHONE_ID]["language"] == "es-MX"
    assert link._read_contexts[PHONE_ID].timezone == "America/Denver"
    assert link._read_contexts[PHONE_ID].language == "es-MX"


def test_phone_sent_turn_gets_locale_context_line_for_nonlocal_zone():
    context = SessionReadContext(
        owner_id="local", phone_id=PHONE_ID, timezone="Asia/Tokyo", language="ja-JP"
    )
    assert phone_locale_context_line(context) == (
        "The user is on their phone: time zone Asia/Tokyo, language ja-JP."
    )


def test_computer_typed_turn_has_no_phone_locale_context_line():
    assert phone_locale_context_line(None) is None
    assert phone_locale_context_line(SessionReadContext(owner_id="local", phone_id=PHONE_ID)) is None


@pytest.mark.parametrize(
    ("timezone", "language", "expected"),
    [
        ("../../etc/passwd", "en-US", (None, "en-US")),
        ("Not/AZone", "en-US", (None, "en-US")),
        ("America/Denver", "not a language", ("America/Denver", None)),
        ("x" * 129, "en-US", (None, "en-US")),
        ("America/Denver", "x" * 65, ("America/Denver", None)),
    ],
)
def test_invalid_phone_locale_values_are_dropped(timezone, language, expected):
    assert normalize_phone_locale({"timezone": timezone, "language": language}) == expected


def test_hello_without_locale_still_pairs_and_clears_stale_values(tmp_path):
    link = make_phone_link(tmp_path)
    link.records[PHONE_ID].update(timezone="Asia/Tokyo", language="ja-JP")

    link._update_phone_locale(PHONE_ID, {})

    assert link.records[PHONE_ID]["key"] == "b" * 64
    assert link.records[PHONE_ID]["timezone"] is None
    assert link.records[PHONE_ID]["language"] is None


# The phone app chats through the assistant transport route, so the locale line
# has to reach that route's single sends and its Send Now batches too.
from unittest.mock import AsyncMock  # noqa: E402

from kollabor_engine.routes import messages  # noqa: E402
from kollabor_engine.session_context import SESSION_READ_CONTEXT_SCOPE_KEY  # noqa: E402
from test_assistant_route import (  # noqa: E402
    _FakeRegistry,
    _FakeSession,
    _install_fake_assistant_stream,
)

TOKYO_LINE = "The user is on their phone: time zone Asia/Tokyo, language ja-JP."


class _PhoneSession(_FakeSession):
    def subscribe(self, context=None):
        return super().subscribe()


def _phone_request():
    context = SessionReadContext(
        owner_id="local", phone_id=PHONE_ID, timezone="Asia/Tokyo", language="ja-JP"
    )
    return SimpleNamespace(scope={"state": {SESSION_READ_CONTEXT_SCOPE_KEY: context}})


def _chat(*ids):
    return [
        {"type": "add-message", "message": {"id": i, "parts": [{"type": "text", "text": i}]}}
        for i in ids
    ]


def _events(*ids):
    return [
        *({"type": "token", "text": i, "request_id": i} for i in ids),
        {"type": "turn_complete", "request_ids": list(ids)},
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("from_phone", [True, False])
async def test_assistant_transport_send_carries_phone_locale_only_from_phone(
    monkeypatch, from_phone
):
    session = _PhoneSession(_events("phone-a"))
    monkeypatch.setattr(messages, "get_session_registry", lambda: _FakeRegistry(session))
    _install_fake_assistant_stream(monkeypatch)

    response = await messages.assistant_transport(
        session.session_id,
        messages.AssistantRequest(commands=_chat("phone-a"), state={"messages": []}),
        _phone_request() if from_phone else None,
    )
    async for _chunk in response.stream:
        pass

    session.send_message.assert_awaited_once()
    kwargs = session.send_message.await_args.kwargs
    if from_phone:
        assert kwargs["prompt_context"] == TOKYO_LINE
    else:
        assert "prompt_context" not in kwargs


@pytest.mark.asyncio
async def test_assistant_transport_send_now_batch_carries_phone_locale(monkeypatch):
    session = _PhoneSession(_events("phone-b", "phone-c"))
    seen = []

    async def admit_batch(items, *, expected_active_request_ids, on_attempt, on_admission, **_):
        seen.extend(items)
        results = [{"accepted": True, "request_id": item["request_id"]} for item in items]
        for index, result in enumerate(results):
            on_attempt(index)
            on_admission(index, result)
        return {
            "accepted": True,
            "complete": True,
            "accepted_count": len(results),
            "reason": None,
            "results": results,
        }

    session.send_message_batch = AsyncMock(side_effect=admit_batch)
    monkeypatch.setattr(messages, "get_session_registry", lambda: _FakeRegistry(session))
    _install_fake_assistant_stream(monkeypatch)

    response = await messages.assistant_transport(
        session.session_id,
        messages.AssistantRequest(
            commands=_chat("phone-b", "phone-c"),
            state={"messages": []},
            force_next_turn=True,
            force_after_request_ids=["active-a"],
        ),
        _phone_request(),
    )
    async for _chunk in response.stream:
        pass

    assert [item.get("prompt_context") for item in seen] == [TOKYO_LINE, TOKYO_LINE]
