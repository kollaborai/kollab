"""The Dispute Resolution Specialist ships as a bundled role with its playbook and evals (#2607)."""

import importlib.util
import json
from pathlib import Path

import pytest
import yaml

from kollabor_ai.prompt_renderer import PromptRenderer

ROOT = Path(__file__).resolve().parents[2]
ROLE = ROOT / "bundles" / "agents" / "dispute-resolution"
SKILL = ROOT / "bundles" / "skills" / "dispute-playbook" / "SKILL.md"
EVALS = ROOT / "tests" / "roles" / "dispute-resolution.yaml"


@pytest.fixture(autouse=True)
def scratch_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    for name in ("OVERRIDES", "LIBRARIES", "ROLES"):
        monkeypatch.delenv(f"KOLLAB_PROMPT_{name}_DIR", raising=False)


def test_role_metadata_names_the_role_and_has_no_terminal():
    meta = json.loads((ROLE / "agent.json").read_text(encoding="utf-8"))
    assert meta["display_name"] == "Dispute Resolution Specialist"
    assert meta["division"] == "Legal"
    assert meta["skills"] == ["dispute-playbook"]
    assert "terminal" not in meta["tools"]


def test_rendered_prompt_has_the_header_and_no_engineering_pack():
    prompt = (ROLE / "system_prompt.md").read_text(encoding="utf-8")
    assert "packs/engineering.md" not in prompt
    rendered = PromptRenderer(
        base_path=ROLE, prompt_bundle="dispute-resolution", skip_volatile=True
    ).render(prompt)
    assert "You are the Dispute Resolution Specialist." in rendered
    assert rendered.count("DONE CHECK") == 1


def test_playbook_skill_frontmatter_matches_its_folder():
    text = SKILL.read_text(encoding="utf-8")
    _, front, _ = text.split("---\n", 2)
    meta = yaml.safe_load(front)
    assert meta["name"] == SKILL.parent.name
    assert meta["description"]


def test_eval_suite_is_valid_for_the_runner():
    spec = importlib.util.spec_from_file_location("role_evals", ROOT / "scripts" / "role_evals.py")
    role_evals = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(role_evals)
    tasks = role_evals.load_tasks(EVALS)
    out_of_lane = [task for task in tasks if task["kind"] == "out_of_lane"]
    assert out_of_lane[0]["checks"]["hands_off_to"] == "Contracts Specialist"
