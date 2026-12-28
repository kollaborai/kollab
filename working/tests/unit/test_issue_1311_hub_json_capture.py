"""Regression coverage for Hub JSON capture event selection (issue #1311)."""

from types import SimpleNamespace

import pytest

from kollabor_tui.display_tap import DisplayTap
from plugins.hub.capture import render_transcript
from plugins.hub.plugin import HubPlugin


class _Coordinator:
    """Publish the semantic and rendered events emitted by the real coordinator."""

    def __init__(self, tap: DisplayTap):
        self._tap = tap

    def display_message_sequence(self, items):
        for message_type, content, kwargs in items:
            self._tap.publish(
                {
                    "type": "message",
                    "message_type": message_type,
                    "content": content,
                    "kwargs": kwargs,
                }
            )
            self._tap.publish({"type": "output", "rendered": content})


def _plugin(tap: DisplayTap) -> HubPlugin:
    plugin = object.__new__(HubPlugin)
    plugin._display_tap = tap
    renderer = SimpleNamespace(message_coordinator=_Coordinator(tap))
    plugin.event_bus = SimpleNamespace(
        get_service=lambda name: renderer if name == "renderer" else None
    )
    return plugin


def _capture(plugin: HubPlugin) -> dict:
    return plugin._get_output_lines(limit=50, format="json", max_chars=10_000)


def test_state_markers_do_not_hide_rendered_output():
    tap = DisplayTap(history_size=20)
    tap.publish({"type": "state_snapshot", "hub_identity": "lapis"})
    tap.publish({"type": "output", "rendered": "visible transcript output"})
    plugin = object.__new__(HubPlugin)
    plugin._display_tap = tap

    transcript = render_transcript(_capture(plugin), identity="lapis")

    assert "visible transcript output" in transcript
    assert "no recent output" not in transcript


@pytest.mark.parametrize(
    ("sender", "target", "observing"),
    [
        ("koordinator", "lapis", False),
        ("lapis", "koordinator", True),
    ],
)
def test_hub_box_is_captured_once_with_hub_metadata(sender, target, observing):
    tap = DisplayTap(history_size=20)
    plugin = _plugin(tap)
    content = "one captured hub message"

    plugin._render_hub_box(sender, target, content, observing=observing)

    page = _capture(plugin)
    transcript = render_transcript(page)

    assert transcript.count(content) == 1
    assert len(page["lines"]) == 1
    payload = page["lines"][0]["payload"]
    assert payload["sender"] == sender
    assert payload["target"] == target
    assert payload["observing"] is observing


def test_repeated_hub_boxes_with_the_same_text_remain_distinct():
    tap = DisplayTap(history_size=20)
    plugin = _plugin(tap)

    plugin._render_hub_box("koordinator", "lapis", "repeat this")
    plugin._render_hub_box("koordinator", "lapis", "repeat this")

    page = _capture(plugin)

    assert len(page["lines"]) == 2
    assert render_transcript(page).count("repeat this") == 2


def test_distinct_message_matching_hub_display_text_is_retained():
    tap = DisplayTap(history_size=20)
    content = "lapis -> koordinator\nhello"
    tap.publish(
        {
            "type": "hub_display",
            "sender": "lapis",
            "target": "koordinator",
            "text": content,
        }
    )
    tap.publish({"type": "message", "message_type": "agent", "content": content})
    tap.publish({"type": "message", "role": "assistant", "text": content})
    plugin = _plugin(tap)

    page = _capture(plugin)

    assert len(page["lines"]) == 2
    assert page["lines"][0]["payload"]["sender"] == "lapis"
    assert page["lines"][1]["text"] == content
