"""A tool call written as text under its function name runs, or errors (#3234).

The request lists tools by function name (``file_edit``) while the prompt
teaches short tags (``<edit>``). A model that mixes them wrote ``<file_edit>``
and ``<terminal><command>``: the first ran nothing and the model was not told,
the second handed the literal ``<command>`` tag to the shell.
"""

import re

import pytest

from kollabor_agent.tool_call_contract import (
    is_text_written_call,
    resolve_text_tool_call,
)
from kollabor_agent.tool_registry import get_registry
from kollabor_ai.response_parser import ResponseParser


def _calls(text: str, parser: ResponseParser | None = None) -> list[dict]:
    parser = parser or ResponseParser()
    tools = parser.get_all_tools(parser.parse_response(text))
    return [resolve_text_tool_call(tool) for tool in tools]


def _file_tools():
    return [t for t in get_registry().list() if t.native_name.startswith("file_")
            and t.category == "file_ops"]


def _sample(tag: str, tool) -> str:
    values = {"integer": "3", "boolean": "true"}
    body = "".join(
        f"<{p.name}>{values.get(p.type, f'some {p.name}')}</{p.name}>"
        for p in tool.parameters
        if p.name != "lines"
    )
    return f"<{tag}>{body}</{tag}>"


def test_the_reported_reply_runs_every_edit() -> None:
    reply = (
        "todo:\n  [ ] apply the fixes\n\n"
        "<file_edit>\n<file>/w/copy.md</file>\n<find> and harness</find>\n"
        "<replace></replace>\n</file_edit>\n\n"
        "<file_edit>\n<file>/w/copy.md</file>\n<find>Waitlist link below.</find>\n"
        "<replace><waitlist link></replace>\n</file_edit>"
    )
    parser = ResponseParser()
    calls = _calls(reply, parser)

    assert [(c["type"], c["file"], c["find"], c["replace"]) for c in calls] == [
        ("file_edit", "/w/copy.md", " and harness", ""),
        ("file_edit", "/w/copy.md", "Waitlist link below.", "<waitlist link>"),
    ]
    parsed = parser.parse_response(reply)
    assert parsed["content"] == "todo:\n  [ ] apply the fixes"
    assert parsed["turn_completed"] is False


@pytest.mark.parametrize("tool", _file_tools(), ids=lambda t: t.native_name)
def test_every_file_tool_reads_the_same_under_both_names(tool) -> None:
    short_tag = "file-find" if tool.native_name == "file_find" else tool.xml_tag_name
    (short,) = _calls(_sample(short_tag, tool))
    (native,) = _calls(_sample(tool.native_name, tool))

    ignored = {"id", "raw", "_position", "name", "input", "arguments"}
    assert {k: v for k, v in native.items() if k not in ignored} == {
        k: v for k, v in short.items() if k not in ignored
    }


def test_the_file_tool_sweep_covers_the_registry() -> None:
    assert len(_file_tools()) >= 15


def test_a_command_tag_inside_terminal_is_the_command() -> None:
    (call,) = _calls(
        "<terminal>\n<command>ls -la ~/w &amp;&amp; echo \"a < b\"</command>\n</terminal>"
    )
    assert call["type"] == "terminal"
    assert call["command"] == 'ls -la ~/w && echo "a < b"'


def test_terminal_options_written_as_tags_or_attributes_are_kept() -> None:
    (nested,) = _calls(
        "<terminal><command>npm run dev</command><background>true</background>"
        "<cwd>/w</cwd></terminal>"
    )
    (attribute,) = _calls(
        '<terminal background="true" cwd="/w"><command>npm run dev</command></terminal>'
    )
    for call in (nested, attribute):
        assert call["command"] == "npm run dev"
        assert call["background"] is True
        assert call["cwd"] == "/w"


def test_a_plain_terminal_tag_is_unchanged() -> None:
    (call,) = _calls('<terminal cwd="/w">grep "<command>" a.txt</terminal>')
    assert call["type"] == "terminal"
    assert call["command"] == 'grep "<command>" a.txt'
    assert not is_text_written_call(call)


def test_a_call_with_a_missing_field_still_reaches_the_tool() -> None:
    """The tool answers with its own error; silence made the model claim success."""
    (call,) = _calls("<file_edit><file>a.md</file></file_edit>")
    assert call["type"] == "file_edit"
    assert "find" not in call


def test_a_registered_hyphen_tag_also_answers_to_its_function_name() -> None:
    parser = ResponseParser()
    parser.register_plugin_tag(
        "web-fetch",
        re.compile(r"<web-fetch>(.*?)</web-fetch>", re.DOTALL),
        "web_fetch",
        lambda m: {"url": m.group(1)},
    )
    (call,) = _calls("<web_fetch><url>https://example.com</url></web_fetch>", parser)
    assert call["type"] == "web_fetch"
    assert call["url"] == "https://example.com"


def test_these_calls_count_as_text_written_so_native_echoes_never_run_twice() -> None:
    for text in (
        "<file_read><file>a.md</file></file_read>",
        "<terminal><command>ls</command></terminal>",
    ):
        (call,) = _calls(text)
        assert is_text_written_call(call)


@pytest.mark.parametrize(
    "text",
    [
        "Write `<file_edit><file>a</file></file_edit>` like this.",
        "```\n<file_edit><file>a</file></file_edit>\n```",
        "<think><file_delete><file>a</file></file_delete></think>done",
        "<note>do not send <file_delete><file>a</file></file_delete></note>",
        "The file_edit tool replaces every match.",
    ],
)
def test_a_quoted_tag_is_text(text: str) -> None:
    assert _calls(text) == []


def test_file_content_that_shows_a_tag_is_written_as_is() -> None:
    body = "Use <file_edit><file>a</file></file_edit> or <edit>&quot;x&quot;</edit>\n"
    for tag in ("file_create", "create"):
        calls = [
            c
            for c in _calls(f"<{tag}><file>doc.md</file><content>{body}</content></{tag}>")
            if c["type"] == "file_create"
        ]
        assert [(c["file"], c["content"]) for c in calls] == [("doc.md", body)]


def test_a_code_span_inside_an_argument_survives() -> None:
    (call,) = _calls(
        "<file_edit><file>a.md</file><find>`old`</find><replace>`new`</replace></file_edit>"
    )
    assert (call["find"], call["replace"]) == ("`old`", "`new`")


def test_a_closing_tag_that_never_comes_is_looked_for_once(monkeypatch) -> None:
    """Looking again for each opening tag took minutes on a 200 KB reply."""
    parser = ResponseParser()
    looked_for = []
    compile_pattern = re.compile

    def counting(pattern, *args, **kwargs):
        looked_for.append(pattern)
        return compile_pattern(pattern, *args, **kwargs)

    monkeypatch.setattr(re, "compile", counting)
    text = "<li>item\n" * 500 + "<file_read><file>a.md</file></file_read>"
    rewritten = parser._read_function_name_tags(text)

    assert looked_for.count("</li>") == 1
    assert "<functions.file_read>" in rewritten


def test_a_stray_quote_after_the_name_is_let_through() -> None:
    (call,) = _calls(
        '<file_grep"><file>a.md</file><pattern>lock-in</pattern></file_grep>'
    )
    assert (call["type"], call["file"], call["pattern"]) == ("file_grep", "a.md", "lock-in")
