"""Issue #2931: a hub_spawn written as an XML tag is hidden and shown as a card.

OpenRouter models write the spawn as a self-closing attribute tag
(``<hub_spawn name="coder" task="..."/>``) or with the task in the ``task``
attribute instead of the element body. The hub_spawn pattern only matched the
body form, so the tag stayed on screen as raw text and the spawn never ran.
These tests drive the real parser and the hub plugin's pipeline registration,
then the display metadata and the engine's history shaping the web UI reads.
"""

from __future__ import annotations

from kollabor_engine.history_xml_tools import web_history

from kollabor_agent.queue_processor import _xml_display_metadata
from kollabor_ai.response_parser import ResponseParser
from plugins.hub.plugin import HubPlugin


class _FakeToolExecutor:
    def __init__(self):
        self.plugin_handlers = {}

    def register_plugin_handler(self, name, handler, *, bypass_scope=False):
        self.plugin_handlers[name] = handler


class _Bus:
    def __init__(self, parser, executor):
        self._services = {"response_parser": parser, "tool_executor": executor}

    def get_service(self, name):
        return self._services.get(name)


def _parser_with_hub_tags():
    parser = ResponseParser()
    executor = _FakeToolExecutor()
    hub = HubPlugin(event_bus=_Bus(parser, executor))
    hub._register_pipeline_tools()
    return parser


def _parse(text):
    parser = _parser_with_hub_tags()
    parsed = parser.parse_response(text)
    return parsed, parser.get_all_tools(parsed)


def test_self_closing_hub_spawn_is_extracted_and_hidden():
    parsed, tools = _parse(
        'Spawning now. <hub_spawn name="coder" task="build the thing"/>'
    )

    assert len(tools) == 1
    assert tools[0]["type"] == "hub_spawn"
    assert tools[0]["name"] == "coder"
    assert tools[0]["task"] == "build the thing"
    assert "<hub_spawn" not in parsed["content"]
    assert "Spawning now." in parsed["content"]


def test_body_form_hub_spawn_still_parses():
    parsed, tools = _parse(
        'Spawning now. <hub_spawn name="coder">build the thing</hub_spawn>'
    )

    assert len(tools) == 1
    assert tools[0]["name"] == "coder"
    assert tools[0]["task"] == "build the thing"
    assert "<hub_spawn" not in parsed["content"]


def test_task_attribute_wins_when_body_is_empty():
    parsed, tools = _parse(
        '<hub_spawn name="coder" task="build the thing"></hub_spawn>'
    )

    assert len(tools) == 1
    assert tools[0]["task"] == "build the thing"
    assert "<hub_spawn" not in parsed["content"]


def test_self_closing_spawn_becomes_a_web_tool_card():
    response = 'Spawning now. <hub_spawn name="coder" task="build the thing"/>'
    parsed, tools = _parse(response)
    metadata = _xml_display_metadata(tools, response, parsed["content"])

    assert metadata["display_content"] == parsed["content"]
    assert metadata["xml_tool_calls"][0]["name"] == "hub_spawn"
    assert metadata["xml_tool_calls"][0]["input"]["task"] == "build the thing"

    history = [
        {"role": "user", "content": "spawn a coder"},
        {"role": "assistant", "content": response, "metadata": metadata},
    ]
    shaped = web_history(history)
    assistant = shaped[1]

    assert "<hub_spawn" not in assistant["content"]
    call = assistant["metadata"]["tool_calls"][0]
    assert call["function"]["name"] == "hub_spawn"
    assert call["function"]["arguments"]["task"] == "build the thing"
    assert "xml_tool_calls" not in assistant["metadata"]
