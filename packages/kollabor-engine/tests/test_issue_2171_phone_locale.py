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
