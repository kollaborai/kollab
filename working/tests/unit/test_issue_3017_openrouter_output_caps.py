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


def test_openrouter_caps_respect_model_and_provider_limits():
    expected = {
        "deepseek/deepseek-v4.1-flash": 384000,
        "deepseek/deepseek-v4.1-flash-1017": 393216,
        "deepseek/deepseek-v4.1-flash-1214": 384000,
        "z-ai/glm-5.2": 131072,
        "z-ai/glm-5.3": 131072,
        "z-ai/glm-5.3-flash": 131072,
        "z-ai/glm-5.4": 131072,
    }
    provider_caps = {
        "deepseek/deepseek-v4.1-flash": 384000,
        "deepseek/deepseek-v4.1-flash-1017": 943718,
        "deepseek/deepseek-v4.1-flash-1214": 384000,
        "z-ai/glm-5.2": 943718,
        "z-ai/glm-5.3": 943718,
        "z-ai/glm-5.3-flash": 943718,
        "z-ai/glm-5.4": 943718,
    }

    # The 2026-12-23 catalog lists :tee variants capped at 65,536 tokens, and a
    # registry entry keeps the lowest cap of the variants sharing its key.
    snapshot = expected | {
        "deepseek/deepseek-v4.1-flash-1017": 65536,
        "deepseek/deepseek-v4.1-flash-1214": 65536,
    }

    registry = json.loads((REPO / "bundles" / "data" / "models.json").read_text())[
        "models"
    ]
    for model_id, limit in expected.items():
        mapped = upd.map_openrouter_model(
            {
                "id": model_id,
                "context_length": 1048576,
                "top_provider": {"max_completion_tokens": provider_caps[model_id]},
            }
        )
        assert mapped["max_output"] == limit
        assert registry[model_id]["max_output"] == snapshot[model_id]


def test_openrouter_aliases_inherit_documented_model_limits():
    aliases = {
        "~deepseek/deepseek-flash-latest": (
            "deepseek/deepseek-v4.1-flash-1214",
            384000,
        ),
        "~z-ai/glm-latest": ("z-ai/glm-5.4", 131072),
        "~z-ai/glm-latest:free": ("z-ai/glm-5.3", 131072),
        "~z-ai/glm-flash-latest": ("z-ai/glm-5.3-flash", 131072),
        "~z-ai/glm-flash-latest:tee": ("z-ai/glm-5.3-flash", 131072),
    }

    registry = json.loads((REPO / "bundles" / "data" / "models.json").read_text())[
        "models"
    ]
    # The alias also has a :tee variant capped at 65,536 tokens.
    snapshot = {"~deepseek/deepseek-flash-latest": 65536}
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
        key = alias.split(":", 1)[0]
        assert registry[key]["max_output"] == snapshot.get(key, limit)


def test_provider_output_cap_below_the_canonical_override_is_preserved():
    mapped = upd.map_openrouter_model(
        {
            "id": "deepseek/deepseek-v4.1-flash-1214:batch",
            "top_provider": {"max_completion_tokens": 384000},
        }
    )

    assert mapped["max_output"] == 384000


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


def test_capability_mappers_preserve_unknown_and_explicit_false():
    openrouter_unknown = upd.map_openrouter_model({"id": "example/model"})
    models_dev_unknown = upd.map_models_dev_model("example/model", {}, "openai")
    openrouter_false = upd.map_openrouter_model(
        {
            "id": "example/model",
            "architecture": {"input_modalities": []},
            "supported_parameters": [],
        }
    )
    models_dev_false = upd.map_models_dev_model(
        "example/model",
        {
            "modalities": {"input": []},
            "tool_call": False,
            "reasoning": False,
        },
        "openai",
    )
    openrouter_malformed = upd.map_openrouter_model(
        {
            "id": "example/model",
            "architecture": {"input_modalities": [True]},
            "supported_parameters": [None],
        }
    )
    models_dev_malformed = upd.map_models_dev_model(
        "example/model",
        {"modalities": {"input": ["image", True]}, "tool_call": "yes"},
        "openai",
    )

    for field in upd.CAPABILITY_FIELDS:
        assert field not in openrouter_unknown
        assert field not in models_dev_unknown
        assert field not in openrouter_malformed
        assert field not in models_dev_malformed
        assert openrouter_false[field] is False
        assert models_dev_false[field] is False


def test_unknown_capabilities_default_only_for_new_models():
    data = {
        "models": {
            "vendor/existing": {
                "provider": "openrouter",
                "context_window": 10,
                "supports_vision": True,
                "supports_tools": True,
                "supports_thinking": True,
            }
        }
    }
    models_dev = {"openai": {"models": {"openai/new": {"limit": {"context": 10}}}}}
    openrouter = {"data": [{"id": "vendor/new", "context_length": 10}]}

    upd.apply_merge(data, models_dev, openrouter, today="2026-12-19")

    for name in ("vendor/existing", "openai/new", "vendor/new"):
        expected = name == "vendor/existing"
        for field in upd.CAPABILITY_FIELDS:
            assert data["models"][name][field] is expected


def test_explicit_capability_updates_apply_when_source_context_is_missing():
    cases = [
        (
            "vendor/openrouter",
            "openrouter",
            {},
            {
                "data": [
                    {
                        "id": "vendor/openrouter",
                        "architecture": {"input_modalities": []},
                        "supported_parameters": [],
                    }
                ]
            },
        ),
        (
            "openai/model",
            "openai",
            {
                "openai": {
                    "models": {
                        "openai/model": {
                            "modalities": {"input": []},
                            "tool_call": False,
                            "reasoning": False,
                        }
                    }
                }
            },
            {"data": []},
        ),
    ]

    for name, provider, models_dev, openrouter in cases:
        data = {
            "models": {
                name: {
                    "provider": provider,
                    "context_window": 100,
                    "max_output": 4096,
                    "supports_vision": True,
                    "supports_tools": True,
                    "supports_thinking": True,
                }
            }
        }

        upd.apply_merge(data, models_dev, openrouter, today="2026-12-19")

        current = data["models"][name]
        assert current["context_window"] == 100
        assert current["max_output"] == 4096
        for field in upd.CAPABILITY_FIELDS:
            assert current[field] is False


def test_canonical_variant_fills_missing_context_and_capabilities():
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
            "pricing": {"prompt": "unknown"},
        },
    ]

    for rows in (variants, list(reversed(variants))):
        additions, _ = upd.merge_sources({"models": {}}, {}, {"data": rows})
        mapped = additions["example/model"]

        assert mapped["context_window"] == 1048576
        assert mapped["max_output"] == 5
        assert mapped["supports_vision"] is True
        assert mapped["supports_tools"] is True
        assert mapped["supports_thinking"] is True
        assert mapped["pricing_in"] == 1000


def test_explicitly_empty_canonical_capabilities_remain_false():
    variants = [
        {
            "id": "example/model:free",
            "context_length": 1048576,
            "top_provider": {"max_completion_tokens": 10},
            "architecture": {"input_modalities": ["image"]},
            "supported_parameters": ["tools", "reasoning"],
        },
        {
            "id": "example/model",
            "context_length": 1000000,
            "top_provider": {"max_completion_tokens": 5},
            "architecture": {"input_modalities": []},
            "supported_parameters": [],
        },
    ]

    for rows in (variants, list(reversed(variants))):
        additions, _ = upd.merge_sources({"models": {}}, {}, {"data": rows})
        mapped = additions["example/model"]

        assert mapped["context_window"] == 1000000
        assert mapped["supports_vision"] is False
        assert mapped["supports_tools"] is False
        assert mapped["supports_thinking"] is False


def test_unknown_alias_keeps_its_source_output_cap():
    mapped = upd.map_openrouter_model(
        {
            "id": "~example/model-latest",
            "alias_target": {"slug": "example/model"},
            "top_provider": {"max_completion_tokens": 16384},
        }
    )

    assert mapped["max_output"] == 16384
