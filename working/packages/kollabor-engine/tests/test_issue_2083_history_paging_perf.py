"""Regression tests for history page serialization and cursor file ownership."""

from kollabor_engine import history_paging
from kollabor_engine.history_paging import build_history_page, load_history_cursor_secret


def _message(index: int) -> dict[str, object]:
    return {
        "role": "user",
        "content": f"message-{index}",
        "metadata": {"source": "synthetic"},
    }


def test_history_page_hashes_prefixes_only_for_final_cursors(monkeypatch):
    monkeypatch.setattr(history_paging, "_CURSOR_SECRET", b"x" * 32)
    history = [_message(index) for index in range(500)]
    digested: list[object] = []
    original_digest = history_paging._digest

    def record_digest(value):
        digested.append(value)
        return original_digest(value)

    monkeypatch.setattr(history_paging, "_digest", record_digest)

    page = build_history_page("session-1", history, limit=50)

    assert page["start_index"] == 450
    assert page["end_index"] == 500
    assert [item["content"] for item in page["history"]] == [
        f"message-{index}" for index in range(450, 500)
    ]
    assert len(digested) <= 2


def test_reading_cursor_key_does_not_close_owned_descriptor_twice(tmp_path, monkeypatch):
    key_path = tmp_path / "history-cursor.key"
    key_path.write_bytes(b"k" * 32)
    close_calls: list[int] = []
    original_close = history_paging.os.close

    def record_close(fd: int) -> None:
        close_calls.append(fd)
        original_close(fd)

    monkeypatch.setattr(history_paging.os, "close", record_close)

    assert load_history_cursor_secret(key_path) == b"k" * 32
    assert close_calls == []


def test_page_one_byte_under_full_page_size_returns_shorter_page(monkeypatch):
    monkeypatch.setattr(history_paging, "_CURSOR_SECRET", b"x" * 32)
    history = [
        {
            "role": "user",
            "content": f"消息-{index}-" + "é" * (index * 19),
            "metadata": {"i": index},
        }
        for index in range(9)
    ]
    full_page = build_history_page("session-1", history, limit=6)
    byte_limit = len(history_paging._canonical_bytes(full_page)) - 1

    page = build_history_page("session-1", history, limit=6, byte_limit=byte_limit)

    assert len(page["history"]) < len(full_page["history"])
    assert len(history_paging._canonical_bytes(page)) <= byte_limit
