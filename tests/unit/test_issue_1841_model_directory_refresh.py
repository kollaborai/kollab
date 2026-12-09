"""Regression coverage for the reviewed bundled model catalog refresh."""

import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
REGISTRY = REPO / "bundles" / "data" / "models.json"


def test_bundled_model_catalog_contains_current_reviewed_values():
    models = json.loads(REGISTRY.read_text(encoding="utf-8"))["models"]
    expected = {
        "deepseek/deepseek-v4-flash-0731": {
            "pricing_in": 0.0458,
            "pricing_out": 0.27,
            "pricing_cached_in": 0.035,
        },
        "deepseek/deepseek-v4-pro-0813": {
            "pricing_in": 0.2948,
            "pricing_cached_in": 0.29,
        },
        "qwen/qwen3.6-35b-a3b": {
            "pricing_in": 0.1,
            "pricing_out": 0.9,
            "pricing_cached_in": 0.05,
        },
        "~deepseek/deepseek-pro-latest": {
            "pricing_in": 0.2948,
            "pricing_cached_in": 0.29,
        },
        "reflection/beam-1.0-501b-a23b": {
            "max_output": 943718,
            "pricing_in": 0.3,
            "pricing_cached_in": 0.04,
        },
        "~deepseek/deepseek-v4-flash-latest": {
            "max_output": 943718,
        },
    }

    actual = {
        model: {field: models[model].get(field) for field in fields}
        for model, fields in expected.items()
    }
    assert actual == expected
