"""Keep OpenRouter provider caps aligned with documented model limits."""

import importlib.util
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "update_model_directory.py"

_spec = importlib.util.spec_from_file_location("kollab_update_model_directory", SCRIPT)
assert _spec and _spec.loader
upd = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = upd
_spec.loader.exec_module(upd)


def test_openrouter_provider_caps_do_not_replace_documented_model_limits():
    expected = {
        "deepseek/deepseek-v4.1-flash": 393216,
        "deepseek/deepseek-v4.1-flash-1017": 393216,
        "deepseek/deepseek-v4.1-flash-1214": 393216,
        "z-ai/glm-5.2": 131072,
        "z-ai/glm-5.3": 131072,
        "z-ai/glm-5.3-flash": 131072,
        "z-ai/glm-5.4": 131072,
    }

    registry = json.loads((REPO / "bundles" / "data" / "models.json").read_text())[
        "models"
    ]
    for model_id, limit in expected.items():
        mapped = upd.map_openrouter_model(
            {
                "id": model_id,
                "context_length": 1048576,
                "top_provider": {"max_completion_tokens": 943718},
            }
        )
        assert mapped["max_output"] == limit
        assert registry[model_id]["max_output"] == limit


def test_openrouter_aliases_inherit_documented_model_limits():
    aliases = {
        "~deepseek/deepseek-flash-latest": (
            "deepseek/deepseek-v4.1-flash-1214",
            393216,
        ),
        "~z-ai/glm-latest": ("z-ai/glm-5.4", 131072),
        "~z-ai/glm-latest:free": ("z-ai/glm-5.3", 131072),
        "~z-ai/glm-flash-latest": ("z-ai/glm-5.3-flash", 131072),
        "~z-ai/glm-flash-latest:tee": ("z-ai/glm-5.3-flash", 131072),
    }

    registry = json.loads((REPO / "bundles" / "data" / "models.json").read_text())[
        "models"
    ]
    for alias, (target, limit) in aliases.items():
        mapped = upd.map_openrouter_model(
            {
                "id": alias,
                "alias_target": {"slug": target},
                "context_length": 1048576,
                "top_provider": {"max_completion_tokens": 943718},
            }
        )
        assert mapped["max_output"] == limit
        assert registry[alias.split(":", 1)[0]]["max_output"] == limit


def test_tagged_openrouter_models_use_the_canonical_output_override():
    mapped = upd.map_openrouter_model(
        {
            "id": "deepseek/deepseek-v4.1-flash-1214:batch",
            "top_provider": {"max_completion_tokens": 384000},
        }
    )

    assert mapped["max_output"] == 393216


def test_colliding_alias_tags_keep_the_smallest_cap_in_any_source_order():
    # These catalog variants share one registry key but report different caps.
    aliases = [
        {
            "id": "~moonshotai/kimi-latest",
            "alias_target": {"slug": "moonshotai/kimi-k3"},
            "context_length": 1048576,
            "top_provider": {"max_completion_tokens": 943718},
        },
        {
            "id": "~moonshotai/kimi-latest:tee",
            "alias_target": {"slug": "moonshotai/kimi-k3"},
            "context_length": 1048576,
            "top_provider": {"max_completion_tokens": 65535},
        },
    ]
    registry = json.loads((REPO / "bundles" / "data" / "models.json").read_text())[
        "models"
    ]
    assert registry["~moonshotai/kimi-latest"]["max_output"] == 65535

    for rows in (aliases, list(reversed(aliases))):
        additions, _ = upd.merge_sources({"models": {}}, {}, {"data": rows})

        assert additions["~moonshotai/kimi-latest"]["max_output"] == 65535


def test_boolean_limits_are_rejected_by_both_catalog_mappers():
    openrouter = upd.map_openrouter_model(
        {
            "id": "example/model",
            "context_length": True,
            "top_provider": {"max_completion_tokens": True},
        }
    )
    models_dev = upd.map_models_dev_model(
        "example/model", {"limit": {"context": True, "output": True}}, "openai"
    )

    assert "context_window" not in openrouter
    assert "max_output" not in openrouter
    assert "context_window" not in models_dev
    assert "max_output" not in models_dev


def test_boolean_alias_caps_do_not_depend_on_source_order():
    aliases = [
        {
            "id": "~example/model-latest",
            "alias_target": {"slug": "example/model"},
            "context_length": 1048576,
            "top_provider": {"max_completion_tokens": True},
        },
        {
            "id": "~example/model-latest:free",
            "alias_target": {"slug": "example/model"},
            "context_length": 1048576,
            "top_provider": {},
        },
    ]

    for rows in (aliases, list(reversed(aliases))):
        additions, _ = upd.merge_sources({"models": {}}, {}, {"data": rows})

        assert "max_output" not in additions["~example/model-latest"]


def test_canonical_variant_fills_missing_context_deterministically():
    variants = [
        {
            "id": "example/model:free",
            "context_length": 1048576,
            "top_provider": {"max_completion_tokens": 10},
            "architecture": {"input_modalities": ["image"]},
            "supported_parameters": ["tools", "reasoning"],
            "pricing": {"prompt": "0.001"},
        },
        {
            "id": "example/model",
            "top_provider": {"max_completion_tokens": 5},
            "architecture": {"input_modalities": []},
            "supported_parameters": [],
            "pricing": {"prompt": "unknown"},
        },
    ]

    for rows in (variants, list(reversed(variants))):
        additions, _ = upd.merge_sources({"models": {}}, {}, {"data": rows})
        mapped = additions["example/model"]

        assert mapped["context_window"] == 1048576
        assert mapped["max_output"] == 5
        assert mapped["supports_vision"] is False
        assert mapped["supports_tools"] is False
        assert mapped["pricing_in"] == 1000


def test_unknown_alias_keeps_its_source_output_cap():
    mapped = upd.map_openrouter_model(
        {
            "id": "~example/model-latest",
            "alias_target": {"slug": "example/model"},
            "top_provider": {"max_completion_tokens": 16384},
        }
    )

    assert mapped["max_output"] == 16384
