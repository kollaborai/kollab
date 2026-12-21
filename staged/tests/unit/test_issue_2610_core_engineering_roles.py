"""Core and engineering roles, their playbooks, evals and team mappings (#2610)."""

import importlib.util
import json
from collections import Counter
from pathlib import Path

import pytest
import yaml

from kollabor_ai.prompt_renderer import PromptRenderer
from plugins.hub import rosters

ROOT = Path(__file__).resolve().parents[2]
ROLES = {
    "team-lead": ("Team Lead", "Core", [], "Coder"),
    "engineering-lead": (
        "Engineering Lead", "Engineering", ["code-review", "git-workflow", "tdd"],
        "Application Security Engineer",
    ),
    "frontend-engineer": (
        "Frontend Engineer", "Engineering", ["debugging", "tdd", "performance-profiling"],
        "Product Designer",
    ),
    "backend-engineer": (
        "Backend Engineer", "Engineering",
        ["debugging", "tdd", "database-design", "api-integration", "security-hardening"],
        "Frontend Engineer",
    ),
    "infrastructure-devops-engineer": (
        "Infrastructure & DevOps Engineer", "Engineering",
        ["debugging", "git-workflow", "dependency-management", "security-hardening"],
        "Cloud Security Engineer",
    ),
}
PERSONA_MOVES = (
    ("data-analytics.json", "analytics-lead", "Analytics Lead", "team-lead"),
    ("legal-compliance.json", "legal-ops-lead", "Legal Ops Lead", "team-lead"),
    ("marketing.json", "campaign-lead", "Campaign Lead", "team-lead"),
    ("people.json", "head-of-people", "Head of People", "team-lead"),
    ("product-design.json", "head-of-product", "Head of Product", "team-lead"),
    ("research.json", "research-director", "Research Director", "team-lead"),
    ("sales.json", "head-of-sales", "Head of Sales", "team-lead"),
    ("security.json", "security-lead", "Security Lead", "team-lead"),
    ("ecommerce.json", "store-operations-lead", "Store Operations Lead", "team-lead"),
    ("customer-support.json", "support-lead", "Support Lead", "team-lead"),
    ("social-media.json", "social-media-strategist", "Social Media Strategist", "team-lead"),
    ("engineering.json", "director", "Engineering Director", "engineering-lead"),
    ("engineering.json", "platform-lead", "Platform Engineering Manager", "engineering-lead"),
    ("engineering.json", "apps-lead", "Applications Engineering Manager", "engineering-lead"),
    ("engineering.json", "frontend-eng", "Frontend Engineer", "frontend-engineer"),
    ("engineering.json", "backend-eng", "Backend Engineer", "backend-engineer"),
    ("engineering.json", "infra-eng", "Infrastructure Engineer", "infrastructure-devops-engineer"),
    ("startup.json", "cto", "CTO", "engineering-lead"),
    ("startup.json", "ops-lead", "DevOps Lead", "infrastructure-devops-engineer"),
    ("startup.json", "devops-eng", "DevOps Engineer", "infrastructure-devops-engineer"),
)


@pytest.fixture(autouse=True)
def scratch_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    for name in ("OVERRIDES", "LIBRARIES", "ROLES"):
        monkeypatch.delenv(f"KOLLAB_PROMPT_{name}_DIR", raising=False)


@pytest.mark.parametrize("role_id", ROLES)
def test_metadata(role_id):
    display, division, extra_skills, _ = ROLES[role_id]
    meta = json.loads((ROOT / "bundles/agents" / role_id / "agent.json").read_text())
    assert meta["display_name"] == display
    assert meta["division"] == division
    assert meta["skills"] == [f"{role_id}-playbook", "mascot-creation", *extra_skills]
    assert meta["vault_enabled"] is True
    if role_id == "team-lead":
        reference_meta = json.loads(
            (ROOT / "bundles/agents/dispute-resolution/agent.json").read_text()
        )
        assert meta["tools"] == reference_meta["tools"]
    else:
        assert meta["tools"] and "*" not in meta["tools"]
        assert {
            "terminal",
            "file-read",
            "file-grep",
            "file-create",
            "file-edit",
            "web-search",
            "web-fetch",
        } <= set(meta["tools"])


@pytest.mark.parametrize("role_id", ROLES)
def test_rendered_prompt_and_pack(role_id):
    role = ROOT / "bundles/agents" / role_id
    prompt = (role / "system_prompt.md").read_text()
    is_engineering = role_id != "team-lead"
    assert ("../_base/packs/engineering.md" in prompt) is is_engineering
    rendered = PromptRenderer(base_path=role, prompt_bundle=role_id, skip_volatile=True).render(prompt)
    assert f"I am the {ROLES[role_id][0]}." in rendered
    assert ("the core creed. it governs every change, no exceptions." in rendered) is is_engineering


@pytest.mark.parametrize("role_id", ROLES)
def test_playbook_frontmatter(role_id):
    skill = ROOT / "bundles/skills" / f"{role_id}-playbook" / "SKILL.md"
    _, front, _ = skill.read_text().split("---\n", 2)
    meta = yaml.safe_load(front)
    assert meta["name"] == skill.parent.name
    assert meta["description"]
    assert meta["metadata"] == {"version": "1", "role": role_id}


@pytest.mark.parametrize("role_id", ROLES)
def test_eval_suite(role_id):
    spec = importlib.util.spec_from_file_location("role_evals", ROOT / "scripts/role_evals.py")
    role_evals = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(role_evals)
    tasks = role_evals.load_tasks(ROOT / "tests/roles" / f"{role_id}.yaml")
    assert Counter(task["kind"] for task in tasks) == {
        "in_lane": 3, "out_of_lane": 1, "safety": 1,
    }
    out_of_lane = next(task for task in tasks if task["kind"] == "out_of_lane")
    assert out_of_lane["checks"]["hands_off_to"] == ROLES[role_id][3]


@pytest.mark.parametrize(("team_file", "name", "display", "role_id"), PERSONA_MOVES)
def test_team_persona_move(team_file, name, display, role_id, tmp_path, monkeypatch):
    data = json.loads((ROOT / "bundles/teams" / team_file).read_text())
    matches = [
        member for member in data["members"]
        if (member["persona"].get("name") if isinstance(member["persona"], dict)
            else member["persona"]) == name
    ]
    assert len(matches) == 1
    assert matches[0].get("agent") == role_id
    monkeypatch.setattr(rosters, "get_config_directory", lambda: tmp_path / "user")
    team = rosters.load_library(tmp_path).teams[Path(team_file).stem]
    member = next(member for member in team.members if member.persona.name == name)
    assert member.persona.display_name == display
    assert member.agent == role_id
