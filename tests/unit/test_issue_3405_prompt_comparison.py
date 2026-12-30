"""The bundled prompt composition comparison ignores changing command output."""

import runpy
from pathlib import Path

from kollabor_ai.prompt_renderer import PromptRenderer


def test_bundled_prompt_comparison_ignores_changing_command_output(tmp_path, monkeypatch):
    calls = []

    def changing_output(self, command):
        calls.append(command)
        return f"changing output {len(calls)}"

    monkeypatch.setattr(PromptRenderer, "_execute_command", changing_output)
    test_file = Path(__file__).with_name("test_issue_2050_agent_type_composition.py")
    comparison = runpy.run_path(str(test_file))["test_untyped_prompt_and_bundled_agent_are_unchanged"]
    comparison(tmp_path, monkeypatch)
    assert calls == []
