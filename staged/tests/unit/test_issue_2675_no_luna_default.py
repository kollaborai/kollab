"""OpenAI and ChatGPT default to the catalog's OpenAI default, not the retired slug (#2675)."""

from __future__ import annotations

import ast
from pathlib import Path

from kollabor.panels.setup import PROVIDERS
from kollabor_ai.model_registry import list_models_for_provider, resolve_default_model
from kollabor_ai.oauth.openai_oauth import pick_best_model
from kollabor_ai.providers.registry import create_config_from_profile

REPO = Path(__file__).resolve().parents[2]
NEW_DEFAULT = "gpt-6-luna"
RETIRED_DEFAULT = "gpt-5.6-luna"


def test_openai_default_is_a_model_the_catalog_offers():
    assert resolve_default_model("openai") == NEW_DEFAULT
    assert NEW_DEFAULT in {name for name, _ in list_models_for_provider("openai")}


def test_empty_catalog_picks_the_openai_default():
    assert pick_best_model([]) == NEW_DEFAULT


def test_setup_openai_and_chatgpt_choices_default_to_it():
    choices = {choice.key: choice for choice in PROVIDERS}
    assert choices["openai"].default_model == NEW_DEFAULT
    assert choices["openai-chatgpt"].default_model == NEW_DEFAULT


def test_registry_fallback_for_a_profile_without_a_model():
    for provider in ("openai", "openai_responses"):
        config = create_config_from_profile({"provider": provider, "api_key": "test-api-key"})
        assert config.model == NEW_DEFAULT, provider


def _runtime_sources():
    yield from (REPO / "kollabor").rglob("*.py")
    for src in (REPO / "packages").glob("*/src"):
        yield from src.rglob("*.py")


def _retired_literal_lines(path: Path) -> list[int]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    # HOSTED_IMAGE_GENERATION_MODELS is a capability list, not a default.
    exempt: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "HOSTED_IMAGE_GENERATION_MODELS"
            for target in node.targets
        ):
            exempt.update(range(node.lineno, node.end_lineno + 1))
    return [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and node.value == RETIRED_DEFAULT
        and node.lineno not in exempt
    ]


def test_no_runtime_source_hardcodes_the_retired_default():
    found = {}
    for path in _runtime_sources():
        lines = _retired_literal_lines(path)
        if lines:
            found[str(path.relative_to(REPO))] = lines
    assert found == {}
