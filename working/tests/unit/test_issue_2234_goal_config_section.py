"""Goal controls share the /config panel and persist reviewer settings."""
import json

from kollabor.panels.config import apply_config_changes, build_config_sections
from kollabor_config.service import ConfigService


def test_goal_section_and_save(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    path = tmp_path / ".kollab" / "config.json"
    path.parent.mkdir()
    config = ConfigService(path, fast_mode=True)
    section = next(s for s in build_config_sections(config) if s["title"] == "Goals")
    widgets = {w["config_path"]: w for w in section["widgets"]}
    assert set(widgets) == {
        "goals.auto_turn_limit", "goals.auto_time_limit_s", "goals.token_budget",
        "goals.reviewer_enabled", "goals.reviewer_prompt", "goals.reviewer_profile",
    }
    assert widgets["goals.reviewer_prompt"]["type"] == "textarea"
    assert apply_config_changes(config, {"goals.reviewer_prompt": "Check the evidence"}, "global")
    assert json.loads(path.read_text())["goals"]["reviewer_prompt"] == "Check the evidence"
