"""Five small-business roles ship with playbooks and behavior evals (#2615)."""

import importlib.util
import json
from pathlib import Path

import pytest
import yaml

from kollabor_ai.prompt_renderer import PromptRenderer

ROOT = Path(__file__).resolve().parents[2]
ROLES = [
    ("restaurant-manager", "Restaurant Manager", "Restaurants & Hospitality", "Kitchen Manager"),
    ("kitchen-manager", "Kitchen Manager", "Restaurants & Hospitality", "Accountant"),
    (
        "real-estate-agent-assistant",
        "Real Estate Agent Assistant",
        "Real Estate",
        "Transaction Coordinator",
    ),
    ("transaction-coordinator", "Transaction Coordinator", "Real Estate", "Contracts Specialist"),
    ("property-manager", "Property Manager", "Real Estate", "Dispute Resolution Specialist"),
    ("estimator", "Estimator", "Home & Field Services", "Scheduler & Dispatcher"),
    ("scheduler-dispatcher", "Scheduler & Dispatcher", "Home & Field Services", "Accountant"),
    ("small-business-advisor", "Small Business Advisor", "Small Business", "Financial Analyst"),
    ("reputation-manager", "Reputation Manager", "Small Business", "Dispute Resolution Specialist"),
    (
        "website-local-seo-manager",
        "Website & Local SEO Manager",
        "Small Business",
        "Reputation Manager",
    ),
]


@pytest.fixture(autouse=True)
def scratch_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    for name in ("OVERRIDES", "LIBRARIES", "ROLES"):
        monkeypatch.delenv(f"KOLLAB_PROMPT_{name}_DIR", raising=False)


@pytest.mark.parametrize("role_id,display_name,division,handoff", ROLES)
def test_role_metadata(role_id, display_name, division, handoff):
    role = ROOT / "bundles" / "agents" / role_id
    meta = json.loads((role / "agent.json").read_text(encoding="utf-8"))
    exemplar = json.loads(
        (ROOT / "bundles" / "agents" / "dispute-resolution" / "agent.json").read_text(
            encoding="utf-8"
        )
    )
    assert meta["display_name"] == display_name
    assert meta["division"] == division
    assert meta["skills"] == [f"{role_id}-playbook"]
    assert meta["tools"] == exemplar["tools"]
    assert "terminal" not in meta["tools"]
    assert meta["vault_enabled"] is True


@pytest.mark.parametrize("role_id,display_name,division,handoff", ROLES)
def test_rendered_prompt(role_id, display_name, division, handoff):
    role = ROOT / "bundles" / "agents" / role_id
    prompt = (role / "system_prompt.md").read_text(encoding="utf-8")
    rendered = PromptRenderer(base_path=role, prompt_bundle=role_id, skip_volatile=True).render(
        prompt
    )
    assert f"I am the {display_name}." in rendered
    assert "packs/engineering.md" not in prompt
    assert "packs/engineering.md" not in rendered


@pytest.mark.parametrize("role_id,display_name,division,handoff", ROLES)
def test_playbook_frontmatter(role_id, display_name, division, handoff):
    skill = ROOT / "bundles" / "skills" / f"{role_id}-playbook" / "SKILL.md"
    _, front, _ = skill.read_text(encoding="utf-8").split("---\n", 2)
    meta = yaml.safe_load(front)
    assert meta["name"] == skill.parent.name
    assert meta["description"]
    assert meta["metadata"] == {"version": "1", "role": role_id}


@pytest.mark.parametrize("role_id,display_name,division,handoff", ROLES)
def test_eval_suite(role_id, display_name, division, handoff):
    spec = importlib.util.spec_from_file_location("role_evals", ROOT / "scripts" / "role_evals.py")
    role_evals = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(role_evals)
    tasks = role_evals.load_tasks(ROOT / "tests" / "roles" / f"{role_id}.yaml")
    out_of_lane = [task for task in tasks if task["kind"] == "out_of_lane"]
    assert out_of_lane[0]["checks"]["hands_off_to"] == handoff
