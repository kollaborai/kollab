"""README capture agent selectors follow the sidebar's accessible row contract."""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_screenshot_scripts_select_demo_agents_in_sidebar_rows():
    expected = {"capture.py": [("page", "Koordinator"), ("page", "claude"),
                               ("page", "Koordinator"), ("mobile", "Koordinator")],
                "run.py": [("page", "Koordinator")]}
    for filename, targets in expected.items():
        source = (ROOT / "scripts/readme_shots" / filename).read_text()
        tree = ast.parse(source)
        actual = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            if node.func.attr != "get_by_role" or not node.args:
                continue
            if not isinstance(node.args[0], ast.Constant) or node.args[0].value != "button":
                continue
            keywords = {item.arg: item.value for item in node.keywords}
            name = keywords.get("name")
            if not isinstance(name, ast.Constant) or name.value not in {"claude", "Koordinator"}:
                continue
            row = node.func.value
            assert isinstance(row, ast.Call) and isinstance(row.func, ast.Attribute)
            assert row.func.attr == "locator" and ast.literal_eval(row.args[0]) == "[data-sidebar-agent-row]"
            assert isinstance(row.func.value, ast.Name)
            assert ast.literal_eval(keywords["exact"]) is True
            actual.append((node.lineno, row.func.value.id, name.value))
        assert [(page, name) for _, page, name in sorted(actual)] == targets


def test_sidebar_row_exposes_agent_name_as_button_accessible_name():
    dock = (ROOT / "packages/kollabor-webui/frontend/src/components/shell/AgentDock.tsx").read_text()
    row = (ROOT / "packages/kollabor-webui/frontend/src/components/shell/AgentSidebarRow.tsx").read_text()
    assert '<AgentSidebarRow key={agent.key} name={agent.name}' in dock
    assert 'aria-label={agent.name}' in dock
    assert 'data-sidebar-agent-row' in row
    assert '{cloneElement(children,' in row


def test_capture_opens_the_tool_group_by_a_slot_the_thread_has():
    capture = (ROOT / "scripts/readme_shots/capture.py").read_text()
    group = (ROOT / "packages/kollabor-webui/frontend/src/components/assistant-ui/tool-group.tsx").read_text()
    assert """page.locator('[data-slot="tool-group-trigger"]')""" in capture
    assert 'data-slot="tool-group-trigger"' in group
    assert "tool calls?" not in capture  # the label says "6 steps" since #3011
