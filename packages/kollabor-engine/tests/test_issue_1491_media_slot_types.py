from typing import get_type_hints

from kollabor_engine.routes import messages


def test_submitted_media_accepts_the_failed_slot_contract() -> None:
    assert messages.MediaSlot.__annotations__ == {
        "ref": str,
        "mime": str,
        "failed": bool,
    }
    assert get_type_hints(messages._assistant_update_message_state)[
        "submitted_media"
    ] == list[list[messages.MediaSlot]] | None
