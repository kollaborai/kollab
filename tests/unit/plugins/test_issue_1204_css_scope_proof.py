"""Scope warnings require structural proof, not a scope-shaped substring."""

import pytest

from kollabor_plugins.plugin_styles import unscoped_css_selectors


@pytest.fixture
def inspect_css(tmp_path):
    stylesheet = tmp_path / "web" / "dist" / "index.css"
    stylesheet.parent.mkdir(parents=True)

    def inspect(source, **kwargs):
        stylesheet.write_text(source, encoding="utf-8")
        return unscoped_css_selectors(
            tmp_path, {"id": "hello", "web": {"style": "web/dist/index.css"}}, **kwargs
        )

    return inspect


@pytest.mark.parametrize(
    "selector",
    [
        ':is([data-plugin=hello] .inside, button)',
        ':where([data-plugin=hello], button)',
        '[data-note="[data-plugin=hello]"] button',
        '[data-plugin=hello] + button',
        '[data-plugin=hello] ~ button',
        '[data-plugin=HELLO] button',
        'button:nth-child(1 of [data-plugin=hello])',
        ':is([data-plugin=hello] + button, [data-plugin=hello] .inside)',
    ],
)
def test_scope_text_does_not_prove_subject_containment(inspect_css, selector):
    assert inspect_css(f"{selector} {{ color: red }}") == [selector]


@pytest.mark.parametrize(
    "source",
    [
        '@starting-style { button { color: red } }',
        '@charset "UTF-8"; @starting-style { button { color: red } }',
        '@layer reset; @starting-style { button { color: red } }',
        '/* build output */ @starting-style { button { color: red } }',
        r'@\73 tarting-style { button { color: red } }',
        '@future-group { @starting-style { button { color: red } } }',
    ],
)
def test_rule_traversal_does_not_depend_on_group_name(inspect_css, source):
    assert inspect_css(source) == ["button"]


@pytest.mark.parametrize("selector", ["& + button", ":is(&, button)", "+ button"])
def test_nested_selector_can_escape_a_scoped_parent(inspect_css, selector):
    source = f"[data-plugin=hello] {{ color: blue; @media all {{ {selector} {{ color: red }} }} }}"
    assert inspect_css(source) == [selector]


@pytest.mark.parametrize(
    "source",
    [
        '[data-plugin=hello] .inside { color: red }',
        '[data-plugin="hello"] > button:hover { color: red }',
        '[data-plugin=hello]:is(.one, .two) button { color: red }',
        '[data-plugin=hello] { color: blue; button { color: red } }',
        '[data-plugin=hello] { @starting-style { & > button { color: red } } }',
        '@scope ([data-plugin=hello]) { button { color: red } }',
        '@media all { [data-plugin=hello] { --example: { button { color: red } }; } }',
        '@keyframes pulse { from { opacity: 0 } to { opacity: 1 } }',
    ],
)
def test_supported_containment_is_quiet(inspect_css, source):
    assert inspect_css(source) == []


def test_statement_rules_do_not_consume_the_next_selector(inspect_css):
    assert inspect_css('@layer reset; button { color: red }') == ["button"]


def test_diagnostic_limit_and_truncation_survive_nested_groups(inspect_css):
    selector = "." + "x" * 200
    source = f"@future-group {{ {selector} {{ color: red }} button {{ color: blue }} }}"
    assert inspect_css(source, limit=1) == [selector[:157] + "…"]
    assert inspect_css(source, limit=0) == []
