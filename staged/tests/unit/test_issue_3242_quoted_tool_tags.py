"""A tool tag quoted inside another tool's text is text, not a call (#3242).

An agent saved a note listing the tags that work. Kollab saved the note and
also ran the three examples in it.
"""

import re

import pytest

from kollabor_ai.response_parser import ResponseParser
from plugins.hub.xml_tags import tag_attrs, tag_pattern

QUOTED = [
    "<terminal>make clean</terminal>",
    '<terminal cwd="/w">ls</terminal>',
    "<terminal-kill>dev</terminal-kill>",
    "<git><action>status</action></git>",
    "<read><file>path</file></read>",
    "<edit><file>path</file><find>a</find><replace>b</replace></edit>",
    "<create><file>path</file><content>...</content></create>",
    "<delete><file>path</file></delete>",
    "<file-find><pattern>*.md</pattern></file-find>",
    '<tool name="search">query</tool>',
    '<tool_call>{"name": "search", "arguments": {}}</tool_call>',
    '<functions.hub_stop>{"name": "lapis"}</functions.hub_stop>',
    "<hub_stop>lapis</hub_stop>",
    "<file_delete><file>path</file></file_delete>",
    "@@@FILE docs/a.md\nbody\n@@@END",
]

# Outer call: its text with a slot, and the field that text ends up in.
OUTER = {
    "vault_write": ('<vault_write keywords="a">{}</vault_write>', "content"),
    "hub_msg": ('<hub_msg to="gtm-lead">{}</hub_msg>', "content"),
    "file_create": (
        "<create><file>doc.md</file><content>{}</content></create>",
        "content",
    ),
    "file_edit": (
        "<edit><file>doc.md</file><find>x</find><replace>{}</replace></edit>",
        "replace",
    ),
    "terminal": ("<terminal>cat > doc.md <<'EOF'\n{}\nEOF</terminal>", "command"),
    "file_append": (
        "<append><file>doc.md</file><content>{}</content></append>",
        "content",
    ),
    "file_insert_after": (
        "<insert_after><file>doc.md</file><pattern>{}</pattern>"
        "<content>x</content></insert_after>",
        "pattern",
    ),
}


@pytest.fixture
def parser() -> ResponseParser:
    parser = ResponseParser()
    parser.register_plugin_tag(
        "vault_write",
        re.compile(r"<vault_write\s*([^>]*?)>(.*?)</vault_write>", re.DOTALL),
        "vault_write",
        lambda m: {"content": m.group(2)},
    )
    parser.register_plugin_tag(
        "hub_msg",
        tag_pattern("hub_msg", required={"to": "some"}, end="body?"),
        "hub_msg",
        lambda m: {"target": tag_attrs(m.group(1))["to"], "content": m.group(2)},
    )
    parser.register_plugin_tag(
        "hub_stop",
        re.compile(r"<hub_stop>(.*?)</hub_stop>", re.DOTALL),
        "hub_stop",
        lambda m: {"name": m.group(1)},
    )
    return parser


def _types(parser: ResponseParser, text: str) -> list[str]:
    return [t["type"] for t in parser.get_all_tools(parser.parse_response(text))]


@pytest.mark.parametrize("quoted", QUOTED)
@pytest.mark.parametrize("outer", OUTER)
def test_only_the_outer_call_runs_and_its_text_is_kept(parser, outer, quoted) -> None:
    template, field = OUTER[outer]
    note = f"Tags that work: {quoted} and that is all."

    (call,) = parser.get_all_tools(parser.parse_response(template.format(note)))

    assert call["type"] == outer
    assert note in call[field]


def test_a_call_tagged_with_its_function_name_quotes_too(parser) -> None:
    body = "Write <file_create><file>a</file><content>b</content></file_create> so."
    (call,) = parser.get_all_tools(
        parser.parse_response(
            f"<file_create><file>doc.md</file><content>{body}</content></file_create>"
        )
    )
    assert call["name"] == "file_create"
    assert call["arguments"] == {"file": "doc.md", "content": body}


def test_a_function_name_call_inside_an_unknown_wrapper_survives(parser) -> None:
    calls = parser.get_all_tools(
        parser.parse_response(
            "<answer><file_create><file>x</file><content>y</content>"
            "</file_create></answer>"
        )
    )

    assert [call.get("name") or call.get("type") for call in calls] == ["file_create"]
    assert calls[0]["arguments"] == {"file": "x", "content": "y"}


def test_a_quote_that_opens_a_tag_does_not_reach_the_next_call(parser) -> None:
    text = (
        '<vault_write keywords="a">start with <terminal> alone</vault_write>\n'
        "<terminal>cat <<E\n<read><file>a</file></read>\nE</terminal>"
    )
    calls = parser.get_all_tools(parser.parse_response(text))
    assert [c["type"] for c in calls] == ["vault_write", "terminal"]
    assert calls[1]["command"] == "cat <<E\n<read><file>a</file></read>\nE"


def test_the_reported_note_runs_nothing_but_the_note(parser) -> None:
    text = (
        '<hub_msg to="gtm-lead">done</hub_msg>\n\n'
        '<vault_write keywords="tooling">Tool form that works: '
        "<read><file>path</file></read>, "
        "<create><file>path</file><content>...</content></create>, "
        "<terminal>plain command</terminal>.</vault_write>"
    )
    parsed = parser.parse_response(text)
    assert [t["type"] for t in parser.get_all_tools(parsed)] == [
        "hub_msg",
        "vault_write",
    ]
    assert parsed["content"] == ""
    assert parsed["raw"] == text


def test_calls_side_by_side_all_run(parser) -> None:
    text = (
        "<read><file>a.md</file></read>\n<terminal>ls</terminal>\n"
        '<vault_write keywords="a">note</vault_write>\n<hub_stop>lapis</hub_stop>'
    )
    assert _types(parser, text) == ["file_read", "terminal", "vault_write", "hub_stop"]


@pytest.mark.parametrize(
    "text",
    [
        # Not calls themselves, so they hide nothing.
        "<answer>first <terminal>ls</terminal></answer>",
        "<message>first <terminal>ls</terminal></message>",
        # A message left open does not swallow the real call after it.
        '<hub_msg to="lapis">on it\n<terminal>ls</terminal>',
        # Nor does a tag named in passing and never closed.
        "I will use <read> next. <terminal>ls</terminal> <read><file>a</file></read>",
    ],
)
def test_a_real_call_is_not_hidden(parser, text) -> None:
    assert "terminal" in _types(parser, text)


def test_a_tag_quoted_inside_a_quoted_tag_does_not_run(parser) -> None:
    text = (
        '<vault_write keywords="a">Never nest: <edit><find><edit><file>a</file>'
        "<find>x</find><replace>y</replace></edit> or <terminal>ls "
        "<read><file>a</file></read></terminal></vault_write>"
    )
    assert _types(parser, text) == ["vault_write"]


def test_the_filename_search_tag_is_not_shown(parser) -> None:
    parsed = parser.parse_response(
        "Looking. <file-find><pattern>*.md</pattern></file-find>"
    )
    assert parsed["content"] == "Looking."


def test_a_session_tag_is_not_the_start_of_a_terminal_tag(parser) -> None:
    calls = parser.get_all_tools(
        parser.parse_response(
            "<terminal-kill>dev</terminal-kill>\n<terminal>ls</terminal>"
        )
    )
    assert [c["type"] for c in calls] == ["terminal_kill", "terminal"]
    assert calls[1]["command"] == "ls"
