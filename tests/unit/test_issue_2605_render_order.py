"""Check the original 15 roles against the #2605 issue base f06cfb1f2d."""

import hashlib
import json
from pathlib import Path

import pytest

from kollabor_ai.prompt_renderer import PromptRenderer

BUNDLES = Path(__file__).resolve().parents[2] / "bundles" / "agents"
BASELINE = json.loads(Path(__file__).with_suffix(".json").read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def isolated_prompt_state(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    for name in ("OVERRIDES", "LIBRARIES", "ROLES"):
        monkeypatch.delenv(f"KOLLAB_PROMPT_{name}_DIR", raising=False)


@pytest.mark.parametrize("role", sorted(BASELINE["unchanged"]))
def test_render_matches_issue_base(role):
    role_dir = BUNDLES / role
    if not role_dir.is_dir():
        role_dir = BUNDLES.parents[1] / ".kollab" / "agents" / role
    prompt = (role_dir / "system_prompt.md").read_text(encoding="utf-8")
    rendered = PromptRenderer(base_path=role_dir, prompt_bundle=role, skip_volatile=True).render(prompt)
    assert hashlib.sha256(rendered.encode("utf-8")).hexdigest() == BASELINE["unchanged"][role]


@pytest.mark.parametrize("role", sorted(BASELINE["non_coding"]))
def test_non_coding_roles_use_the_base_without_the_pack(role):
    role_dir = BUNDLES / role
    if not role_dir.is_dir():
        role_dir = BUNDLES.parents[1] / ".kollab" / "agents" / role
    prompt = (role_dir / "system_prompt.md").read_text(encoding="utf-8")
    assert "../_base/base_prompt.md" in prompt
    assert "../_base/packs/engineering.md" not in prompt
    rendered = PromptRenderer(base_path=role_dir, prompt_bundle=role, skip_volatile=True).render(prompt)
    assert hashlib.sha256(rendered.encode("utf-8")).hexdigest() == BASELINE["non_coding"][role]
