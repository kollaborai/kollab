"""Remote settings responses preserve finite floating-point JSON values."""

from types import SimpleNamespace

import pytest

from plugins.hub.secure_conversation import _append_and_read_frame, _encode_frame


@pytest.mark.parametrize(
    ("panel", "settings"),
    [
        ("Configuration", {"temperature": 0.7}),
        ("Voice", {"similarity_boost": 0.75}),
    ],
)
def test_secure_response_frame_round_trips_remote_panel_floats(panel, settings):
    response = {"v": 1, "result": {"panel": panel, "settings": settings}}
    state = SimpleNamespace(receive_buffer=bytearray())

    assert _append_and_read_frame(state, _encode_frame(response)) == response
