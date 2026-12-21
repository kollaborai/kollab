"""The prompt and metadata required of rewritten bundled roles (#2606)."""

import json
from pathlib import Path

import pytest

from kollabor_ai.prompt_sections import count_tokens

ROOT = Path(__file__).resolve().parents[2]
AGENTS = ROOT / "bundles" / "agents"
SKILLS = ROOT / "bundles" / "skills"
LEGACY_ROLES = {
    "coder",
    "community",
    "creative-writer",
    "data-analyst",
    "default",
    "kollabor",
    "koordinator",
    "maintainer",
    "native",
    "pr-shepherd",
    "release-planner",
    "research",
    "tech-dude",
    "technical-writer",
    "triager",
}
LABELS = (
    "IDENTITY",
    "SCOPE",
    "INTAKE",
    "METHOD",
    "DOMAIN KNOWLEDGE",
    "DELIVERABLES",
    "TOOLS",
    "SAFETY",
    "DONE CHECK",
)


@pytest.fixture(autouse=True)
def scratch_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    for name in ("OVERRIDES", "LIBRARIES", "ROLES"):
        monkeypatch.delenv(f"KOLLAB_PROMPT_{name}_DIR", raising=False)

    # tiktoken downloads uncached vocabularies; unit tests must stay offline.
    try:
        import tiktoken.load
    except ImportError:
        return
    read_file = tiktoken.load.read_file

    def read_local_only(path, *args, **kwargs):
        if str(path).startswith(("http://", "https://")):
            raise OSError("unit tests do not download tokenizers")
        return read_file(path, *args, **kwargs)

    monkeypatch.setattr(tiktoken.load, "read_file", read_local_only)


def check_roles(agents: Path, skills: Path, legacy: set[str]) -> list[str]:
    """Return all structural problems, including stale allowlist entries."""
    problems = []
    for name in sorted(legacy):
        if not all(
            (agents / name / path).is_file() for path in ("system_prompt.md", "agent.json", "sections/00-header.md")
        ):
            problems.append(f"stale legacy role: {name}")

    for role in sorted(agents.iterdir()):
        if not role.is_dir() or role.name.startswith("_") or role.name == "system":
            continue

        role_problems = []
        def problem(message):
            role_problems.append(message)
            if role.name not in legacy:
                problems.append(f"{role.name}: {message}")

        if not (role / "system_prompt.md").is_file():
            problem("system_prompt.md is missing")
        header = role / "sections" / "00-header.md"
        if not header.is_file():
            problem("sections/00-header.md is missing")
        else:
            text = header.read_text(encoding="utf-8")
            lines = [line.strip() for line in text.splitlines()]
            positions = []
            for label in LABELS:
                indexes = [index for index, line in enumerate(lines) if line == label]
                if not indexes:
                    problem(f"missing label: {label}")
                elif len(indexes) != 1:
                    problem(f"label must appear once: {label}")
                else:
                    positions.append(indexes[0])
            if positions != sorted(positions):
                problem("labels must appear in the required order")
            tokens = count_tokens(text)
            if not 1000 <= tokens <= 3000:
                problem(f"header must contain 1,000-3,000 tokens (got {tokens})")

        metadata = role / "agent.json"
        if not metadata.is_file():
            problem("agent.json is missing")
            continue
        try:
            data = json.loads(metadata.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("metadata is not an object")
        except ValueError, UnicodeError:
            problem("agent.json must be a JSON object")
            continue

        for name in ("display_name", "description", "division"):
            if not isinstance(data.get(name), str):
                problem(f"{name} must be a string")
        description = data.get("description")
        if isinstance(description, str) and len(description) > 80:
            problem("description must be at most 80 characters")
        tools = data.get("tools")
        if (
            not isinstance(tools, list)
            or not tools
            or not all(isinstance(name, str) and name.strip() for name in tools)
        ):
            problem("tools must be a non-empty list of names")
        names = data.get("skills", [])
        if not isinstance(names, list) or not all(
            isinstance(name, str)
            and name not in ("", ".", "..")
            and "/" not in name
            and "\\" not in name
            and "\0" not in name
            for name in names
        ):
            problem("skills must be a list of skill names")
        else:
            if names != ["*"]:
                for name in names:
                    if not (skills / name / "SKILL.md").is_file():
                        problem(f"skill does not exist: {name}")
        default_names = data.get("default_skills", [])
        if not isinstance(default_names, list) or not all(
            isinstance(name, str)
            and name not in ("", ".", "..", "*")
            and "/" not in name
            and "\\" not in name
            and "\0" not in name
            for name in default_names
        ):
            problem("default_skills must be a list of skill names")
        else:
            for name in default_names:
                if not (skills / name / "SKILL.md").is_file():
                    problem(f"default skill does not exist: {name}")
        if role.name in legacy:
            if not role_problems:
                problems.append(f"stale legacy role: {role.name}")
    return problems


@pytest.fixture
def role_tree(tmp_path):
    agents = tmp_path / "agents"
    role = agents / "example"
    sections = role / "sections"
    sections.mkdir(parents=True)
    (role / "system_prompt.md").write_text("role wrapper", encoding="utf-8")
    (sections / "00-header.md").write_text("\n".join(LABELS) + "\n" + "worker " * 1500, encoding="utf-8")
    (role / "agent.json").write_text(
        json.dumps(
            {
                "display_name": "Example Role",
                "description": "A role-specific description.",
                "division": "Example",
                "tools": ["file_read"],
                "skills": ["example-skill"],
            }
        ),
        encoding="utf-8",
    )
    skills = tmp_path / "skills"
    (skills / "example-skill").mkdir(parents=True)
    (skills / "example-skill" / "SKILL.md").write_text("skill", encoding="utf-8")
    return agents, skills, role


def test_all_rewritten_bundles_meet_the_standard():
    assert check_roles(AGENTS, SKILLS, LEGACY_ROLES) == []


def test_valid_role_passes(role_tree):
    agents, skills, _ = role_tree
    assert check_roles(agents, skills, set()) == []


@pytest.mark.parametrize(
    ("case", "message"),
    [
        ("missing_prompt", "system_prompt.md is missing"),
        ("missing_header", "sections/00-header.md is missing"),
        ("missing_metadata", "agent.json is missing"),
        ("bad_json", "agent.json must be a JSON object"),
        ("missing_label", "missing label: SAFETY"),
        ("inline_label", "missing label: SCOPE"),
        ("wrong_order", "labels must appear in the required order"),
        ("short", "header must contain 1,000-3,000 tokens"),
        ("long", "header must contain 1,000-3,000 tokens"),
        ("display_name", "display_name must be a string"),
        ("description_type", "description must be a string"),
        ("description_length", "description must be at most 80 characters"),
        ("division", "division must be a string"),
        ("tools", "tools must be a non-empty list"),
        ("bad_skills", "skills must be a list of skill names"),
        ("missing_skill", "skill does not exist: missing-skill"),
        ("escaping_skill", "skills must be a list of skill names"),
    ],
)
def test_role_checker_reports_each_rule(role_tree, case, message):
    agents, skills, role = role_tree
    header = role / "sections" / "00-header.md"
    metadata = role / "agent.json"
    if case == "missing_prompt":
        (role / "system_prompt.md").unlink()
    elif case == "missing_header":
        header.unlink()
    elif case == "missing_metadata":
        metadata.unlink()
    elif case == "bad_json":
        metadata.write_text("[]", encoding="utf-8")
    elif case in {"missing_label", "inline_label", "wrong_order", "short", "long"}:
        text = header.read_text(encoding="utf-8")
        if case == "missing_label":
            text = text.replace("SAFETY\n", "")
        elif case == "inline_label":
            text = text.replace("SCOPE\n", "SCOPE: duties\n")
        elif case == "wrong_order":
            text = text.replace("IDENTITY\nSCOPE", "SCOPE\nIDENTITY")
        elif case == "short":
            text = "\n".join(LABELS)
        else:
            text = "\n".join(LABELS) + "\n" + "worker " * 5000
        header.write_text(text, encoding="utf-8")
    else:
        data = json.loads(metadata.read_text(encoding="utf-8"))
        field, value = {
            "display_name": ("display_name", None),
            "description_type": ("description", 1),
            "description_length": ("description", "x" * 81),
            "division": ("division", None),
            "tools": ("tools", []),
            "bad_skills": ("skills", "example-skill"),
            "missing_skill": ("skills", ["missing-skill"]),
            "escaping_skill": ("skills", ["../example-skill"]),
        }[case]
        data[field] = value
        metadata.write_text(json.dumps(data), encoding="utf-8")

    assert any(message in problem for problem in check_roles(agents, skills, set()))


def test_legacy_entry_must_still_exist(role_tree):
    agents, skills, _ = role_tree
    assert any("stale legacy role: removed" in p for p in check_roles(agents, skills, {"removed"}))


def test_legacy_entry_must_still_be_a_role(role_tree):
    agents, skills, role = role_tree
    (role / "system_prompt.md").unlink()
    assert any("stale legacy role: example" in p for p in check_roles(agents, skills, {"example"}))


def test_legacy_entry_must_not_be_compliant(role_tree):
    agents, skills, _ = role_tree
    assert any("stale legacy role: example" in p for p in check_roles(agents, skills, {"example"}))


def test_header_token_measurement_uses_the_project_counter(role_tree):
    _, _, role = role_tree
    text = (role / "sections" / "00-header.md").read_text(encoding="utf-8")
    assert 1000 <= count_tokens(text) <= 3000


def test_default_skills_must_exist_in_the_skill_library(role_tree):
    agents, skills, role = role_tree
    metadata = role / "agent.json"
    data = json.loads(metadata.read_text(encoding="utf-8"))
    data["default_skills"] = ["missing-skill"]
    metadata.write_text(json.dumps(data), encoding="utf-8")

    problems = check_roles(agents, skills, set())

    assert "example: default skill does not exist: missing-skill" in problems


def test_all_skills_selector_is_valid(role_tree):
    agents, skills, role = role_tree
    metadata = role / "agent.json"
    data = json.loads(metadata.read_text(encoding="utf-8"))
    data["skills"] = ["*"]
    metadata.write_text(json.dumps(data), encoding="utf-8")

    assert check_roles(agents, skills, set()) == []
