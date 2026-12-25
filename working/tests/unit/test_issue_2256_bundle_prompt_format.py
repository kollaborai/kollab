"""Bundled agent prompts read well in the web UI as well as the terminal (#2256)."""

import re
from pathlib import Path

import pytest

from kollabor_ai.prompt_sections import PromptSectionWalker, _section_title

BUNDLES = Path(__file__).resolve().parents[2] / "bundles" / "agents"
AGENTS = sorted(p.name for p in BUNDLES.iterdir() if (p / "system_prompt.md").is_file())
SECTIONS = BUNDLES / "_base" / "sections"
OUTPUT_RULES = SECTIONS / "meta" / "output-formatting.md"
# The web task panel reads a todo block as a "todo:" line, then bare "[ ]" / "[x]"
# lines (packages/kollabor-webui/frontend/src/utils/todo-list.ts).
TODO_LABEL = re.compile(r"^\s*todo:\s*$", re.IGNORECASE)
TODO_ITEM = re.compile(r"^\s*\[[ xX]\]\s+\S")


@pytest.fixture(autouse=True)
def scratch_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    for name in ("OVERRIDES", "LIBRARIES", "ROLES"):
        monkeypatch.delenv(f"KOLLAB_PROMPT_{name}_DIR", raising=False)


@pytest.mark.parametrize("agent", AGENTS)
def test_every_bundled_section_has_a_title_case_name(agent):
    sections = PromptSectionWalker().walk(agent)
    assert sections
    title_case = r"[A-Z0-9][\w()&/'-]*( [A-Z0-9][\w()&/'-]*)*"
    bad = {s.key: s.title for s in sections if not re.fullmatch(title_case, s.title)}
    assert bad == {}


def test_title_prefers_heading_then_key():
    assert _section_title("# Short Rules\nbody\n", "short") == "Short Rules"
    assert (
        _section_title('<trender type="include" path="a.md" />\n', "base_prompt")
        == "Base Prompt"
    )
    assert _section_title("", "shared-header") == "Shared Header"
    assert (
        _section_title("plain first line\n", "01-session-context") == "Session Context"
    )


def test_output_rules_use_markdown_both_surfaces_render():
    text = OUTPUT_RULES.read_text(encoding="utf-8")
    assert "web UI" in text
    assert "Do not use markdown" not in text
    for allowed in ("**bold**", "`inline code`", "fenced code"):
        assert allowed in text
    for banned in ("tables", "# headings", "emojis"):
        assert banned in text
    base = (BUNDLES / "_base" / "base_prompt.md").read_text(encoding="utf-8")
    assert "sections/meta/output-formatting.md" in base
    assert not (SECTIONS / "meta" / "terminal-formatting.md").exists()


def test_todo_example_matches_the_web_task_panel():
    lines = (
        (SECTIONS / "protocols" / "task-planning.md")
        .read_text(encoding="utf-8")
        .splitlines()
    )
    starts = [i for i, line in enumerate(lines) if TODO_LABEL.match(line)]
    assert starts, "task-planning.md must show the todo: label the web task panel reads"
    assert TODO_ITEM.match(lines[starts[0] + 1])


@pytest.mark.parametrize("agent", ["coder", "data-analyst", "native", "default"])
def test_generic_headers_do_not_claim_terminal_only(agent):
    header = (BUNDLES / agent / "sections" / "00-header.md").read_text(encoding="utf-8")
    assert "terminal-driven development" not in header
    assert "works in the terminal." not in header
