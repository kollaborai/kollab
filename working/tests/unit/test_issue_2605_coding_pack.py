"""Preserve bundled prompt sections while moving coding rules into a pack (#2605)."""

import hashlib
import json
import os
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest

from kollabor_agent.agent_manager import AgentManager
from kollabor_ai.prompt_renderer import PromptRenderer
from kollabor_ai.prompt_sections import INCLUDE_RE, PromptSectionWalker

BUNDLES = Path(__file__).resolve().parents[2] / "bundles" / "agents"
LOCAL = BUNDLES.parents[1] / ".kollab" / "agents"
AGENTS = sorted(p.name for root in (BUNDLES, LOCAL) for p in root.iterdir() if (p / "system_prompt.md").is_file())


def role_dir(role):
    local = LOCAL / role
    return local if local.is_dir() else BUNDLES / role


def walker():
    return PromptSectionWalker(agent_manager=AgentManager(project_path=BUNDLES.parents[1]))
BASE = BUNDLES / "_base" / "base_prompt.md"
SECTIONS = BUNDLES / "_base" / "sections"
PACK = BUNDLES / "_base" / "packs" / "engineering.md"
BASELINE = Path(__file__).with_suffix(".json")
# The roles that existed at the issue base. Roles added later choose their own packs.
ROLES = sorted(json.loads(BASELINE.read_text(encoding="utf-8"))) if BASELINE.is_file() else AGENTS
CODING_SECTIONS = [
    "protocols/code-review.md",
    "meta/thoroughness-mandate.md",
    "practices/engineering-discipline.md",
    "practices/testing.md",
    "practices/debugging.md",
    "practices/dependencies.md",
    "practices/security.md",
    "practices/performance.md",
]


@pytest.fixture(autouse=True)
def scratch_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    for name in ("OVERRIDES", "LIBRARIES", "ROLES"):
        monkeypatch.delenv(f"KOLLAB_PROMPT_{name}_DIR", raising=False)


@pytest.fixture(autouse=True)
def avoid_tokenizer_downloads(monkeypatch):
    monkeypatch.setattr("kollabor_ai.prompt_sections.count_tokens", lambda _text: 0)


def _inline_content(role):
    """Match the walker's top-level inline sections, including their order."""
    prompt = (role_dir(role) / "system_prompt.md").read_text(encoding="utf-8")
    pos = 0
    for match in INCLUDE_RE.finditer(prompt):
        inline = prompt[pos : match.start()].strip()
        if len(inline) >= 20:
            yield inline
        pos = match.end()
    tail = prompt[pos:].strip()
    if len(tail) >= 20:
        yield tail


def _section_hashes(role):
    """Hash section text and the base's non-include text, not include wiring."""
    inline = iter(_inline_content(role))
    hashes = []
    for section in walker().walk(role):
        if section.source_path is None:
            content = next(inline)
        else:
            path = Path(section.source_path)
            content = path.read_text(encoding="utf-8")
            if path in (BASE, PACK):
                # The wrapper's include tags move; its own prompt text must not.
                content = "".join(
                    line for line in content.splitlines(keepends=True) if not INCLUDE_RE.fullmatch(line.strip())
                )
        hashes.append(hashlib.sha256(content.encode("utf-8")).hexdigest())
    return sorted(hashes)


def _write_baseline():
    """Generate the fixture on the unchanged issue base, outside pytest/CI."""
    with (
        tempfile.TemporaryDirectory(prefix="kollab-2605-baseline-") as tmp,
        patch("kollabor_ai.prompt_sections.count_tokens", return_value=0),
    ):
        os.environ["HOME"] = os.environ["USERPROFILE"] = tmp
        for name in ("OVERRIDES", "LIBRARIES", "ROLES"):
            os.environ.pop(f"KOLLAB_PROMPT_{name}_DIR", None)
        os.chdir(tmp)
        baseline = {role: _section_hashes(role) for role in AGENTS}
        BASELINE.write_text(json.dumps(baseline, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {BASELINE} for {len(baseline)} roles")


def test_baseline_roles_still_exist():
    assert len(ROLES) == 15
    assert set(ROLES) <= set(AGENTS)


@pytest.mark.parametrize("role", ROLES)
def test_section_contents_match_the_issue_base(role):
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    assert _section_hashes(role) == baseline[role]


@pytest.mark.parametrize("role", ROLES)
def test_coding_sections_keep_their_original_positions(role):
    sources = []
    for section in walker().walk(role):
        if section.source_path is not None:
            source = Path(section.source_path)
            if source.is_relative_to(SECTIONS):
                sources.append(source.relative_to(SECTIONS).as_posix())
    expected = [
        "protocols/response-patterns.md",
        "protocols/code-review.md",
        "protocols/task-planning.md",
        "meta/quality-assurance.md",
        "meta/thoroughness-mandate.md",
        "meta/resource-limits.md",
        "practices/engineering-discipline.md",
        "practices/error-handling.md",
        *CODING_SECTIONS[3:],
        "practices/dirty-worktree.md",
    ]
    positions = [sources.index(path) for path in expected]
    assert positions == sorted(positions)


@pytest.mark.parametrize("role", ROLES)
def test_coding_sections_render_once(role):
    directory = role_dir(role)
    prompt = (directory / "system_prompt.md").read_text(encoding="utf-8")
    rendered = PromptRenderer(base_path=directory, prompt_bundle=role, skip_volatile=True).render(prompt)
    for path in CODING_SECTIONS:
        content = (SECTIONS / path).read_text(encoding="utf-8")
        assert rendered.count(content) == 1, path


def test_base_and_engineering_pack_include_the_expected_sections():
    base_includes = INCLUDE_RE.findall(BASE.read_text(encoding="utf-8"))
    assert not set(base_includes).intersection(f"sections/{p}" for p in CODING_SECTIONS)
    pack_includes = INCLUDE_RE.findall(PACK.read_text(encoding="utf-8"))
    coding = [f"../sections/{path}" for path in CODING_SECTIONS]
    assert [path for path in pack_includes if path in coding] == coding
    # The pack supplies the original interleaved wrapper for coding roles.
    assert [path.replace("../sections/", "sections/") for path in pack_includes if path not in coding] == base_includes


@pytest.mark.parametrize("role", ROLES)
def test_role_includes_engineering_pack(role):
    lines = (role_dir(role) / "system_prompt.md").read_text(encoding="utf-8").splitlines()
    assert lines.count('<trender type="include" path="../_base/packs/engineering.md" />') == 1
    assert '<trender type="include" path="../_base/base_prompt.md" />' not in lines


if __name__ == "__main__" and os.environ.get("KOLLAB_GENERATE_2605_BASELINE") == "1":
    _write_baseline()
