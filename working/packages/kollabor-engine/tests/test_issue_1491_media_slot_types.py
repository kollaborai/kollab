from typing import List, Optional, get_type_hints

from kollabor_engine.routes import messages


def test_submitted_media_accepts_the_failed_slot_contract() -> None:
    assert messages.MediaSlot.__required_keys__ == {"ref", "mime"}
    assert messages.MediaSlot.__optional_keys__ == {"failed"}
    assert get_type_hints(messages.MediaSlot, include_extras=True) == {
        "ref": str,
        "mime": str,
        "failed": messages.NotRequired[bool],
    }
    assert get_type_hints(messages._assistant_update_message_state)[
        "submitted_media"
    ] == Optional[List[List[messages.MediaSlot]]]
