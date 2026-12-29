"""Keep startup notices out of the release demo's one-second pre-roll."""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_story_hides_startup_notices_before_waiting_for_agents():
    source = (ROOT / "scripts/readme_shots/run.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    story = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "script_story"
    )
    style_calls = [
        node for node in ast.walk(story)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "page"
        and node.func.attr == "add_style_tag"
    ]
    waits = [
        node for node in ast.walk(story)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "page"
        and node.func.attr == "wait_for_timeout"
    ]

    assert len(style_calls) == 1
    style_content = next(kw.value.value for kw in style_calls[0].keywords if kw.arg == "content")
    assert '[data-slot="kollab_online-notice"]' in style_content
    assert style_calls[0].lineno < min(call.lineno for call in waits)
