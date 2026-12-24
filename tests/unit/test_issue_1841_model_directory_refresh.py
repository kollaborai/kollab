"""Regression coverage for the reviewed bundled model catalog refresh."""

import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
REGISTRY = REPO / "bundles" / "data" / "models.json"


def test_bundled_model_catalog_contains_current_reviewed_values():
    models = json.loads(REGISTRY.read_text(encoding="utf-8"))["models"]
    expected = {
        "deepseek/deepseek-v4-flash-0731": {
            "pricing_in": 0.06,
            "pricing_out": 0.18,
            "pricing_cached_in": 0.015,
        },
        "deepseek/deepseek-v4-pro": {
            "pricing_in": 0.644,
            "pricing_out": 1.5722,
            "pricing_cached_in": 0.21,
        },
        "deepseek/deepseek-v4-pro-0813": {
            "pricing_in": 0.66,
            "pricing_out": 1.98,
            "pricing_cached_in": 0.022,
        },
        "qwen/qwen3.6-35b-a3b": {
            "pricing_in": 0.12,
            "pricing_out": 0.9,
            "pricing_cached_in": 0.108,
        },
        "~deepseek/deepseek-pro-latest": {
            "pricing_in": 0.66,
            "pricing_out": 1.98,
            "pricing_cached_in": 0.022,
        },
        "reflection/beam-1.0-501b-a23b": {
            "max_output": 131072,
            "pricing_in": 0.125,
            "pricing_out": 0.4,
            "pricing_cached_in": 0.015,
        },
        "~deepseek/deepseek-v4-flash-latest": {
            "max_output": 384000,
        },
    }

    actual = {
        model: {field: models[model].get(field) for field in fields}
        for model, fields in expected.items()
    }
    assert actual == expected
