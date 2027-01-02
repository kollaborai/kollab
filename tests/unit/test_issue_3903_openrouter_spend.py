"""Discovered OpenRouter prices remain available to a new agent session (#3903)."""

import time
from types import SimpleNamespace

import pytest

from kollabor.llm.llm_coordinator import LLMService
from kollabor.state.local import LocalStateService
from kollabor_agent.spend_limit import SpendLimit
from kollabor_ai import model_catalog
from kollabor_ai.cost_calculator import calculate_cost
from kollabor_ai.pricing_registry import PricingRegistry
from kollabor_ai.usage_ledger import price_usage, resolve_pricing


@pytest.mark.asyncio
async def test_catalog_price_survives_new_session_and_tracks_selection(tmp_path, monkeypatch):
    catalog = {"data": [
        {"id": "deepseek/synthetic-r1", "pricing": {"prompt": "0.000002", "completion": "0.000004"}},
        {"id": "deepseek/unpriced", "pricing": {}},
    ]}

    class Client:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            pass

        async def get(self, _url):
            return SimpleNamespace(raise_for_status=lambda: None, json=lambda: catalog)

    monkeypatch.setattr("kollabor_ai.providers.openrouter_model_info.httpx.AsyncClient", Client)
    monkeypatch.setattr(model_catalog, "_cache_file", lambda: tmp_path / "catalog.json")
    monkeypatch.setattr("kollabor_ai.pricing_registry.resolve_global_path", lambda _name: tmp_path / "missing")
    monkeypatch.setattr(model_catalog, "_MEMORY_CACHE", {})
    PricingRegistry.reset()

    profile = SimpleNamespace(name="router", provider="openrouter", get_provider=lambda: "openrouter")
    models = await model_catalog.get_provider_models(profile)
    assert "deepseek/synthetic-r1" in [model["id"] for model in models]

    # A fresh agent process uses the saved catalog, not the discovery process's registry.
    PricingRegistry.reset()
    model_catalog._MEMORY_CACHE.clear()
    api = SimpleNamespace(effective_provider_type="openrouter", effective_model="deepseek/synthetic-r1")
    llm = LLMService.__new__(LLMService)
    llm.api_service = api
    llm._profile_selects_acp = lambda: (False, False)
    llm.go_on_after_limit = lambda: None
    stats = {}
    llm.spend_limit = SpendLimit(tmp_path, lambda: "agent", stats, llm._next_model_has_price)
    state = LocalStateService(llm, None)
    assert (await state.get_spend_limit())["price_known"] is True
    assert (await state.set_spend_limit(1))["paused"] is False
    assert price_usage(resolve_pricing("openrouter", api.effective_model), 100000, 200000) == pytest.approx(1)
    stats["total_cost_usd"] = 1
    assert (await state.get_spend_limit())["paused"] is True
    stats.clear()
    assert (await state.get_spend_limit())["used_usd"] == 0
    api.effective_model = "deepseek/unpriced"
    assert (await state.get_spend_limit())["price_known"] is False
    assert (await state.get_spend_limit())["paused"] is True
    api.effective_provider_type = "another-provider"
    api.effective_model = "unknown-model-3903"
    assert (await state.get_spend_limit())["price_known"] is False
    api.effective_provider_type = "openrouter"
    api.effective_model = "deepseek/synthetic-r1"
    assert (await state.get_spend_limit())["paused"] is False
    PricingRegistry.reset()


def test_only_exact_valid_catalog_rates_are_used(tmp_path, monkeypatch):
    monkeypatch.setattr(model_catalog, "_cache_file", lambda: None)
    monkeypatch.setattr("kollabor_ai.pricing_registry.resolve_global_path", lambda _name: tmp_path / "missing")
    monkeypatch.setattr(model_catalog, "_MEMORY_CACHE", {"router": {
        "provider": "openrouter", "timestamp": time.time(), "models": [
            {"id": "vendor/model", "pricing": {"prompt": "0.000002", "completion": "0.000004"}},
            {"id": "vendor/bad", "pricing": {"prompt": "NaN", "completion": "1"}},
            {"id": "vendor/missing", "pricing": {"prompt": "1"}},
        ],
    }})
    PricingRegistry.reset()
    assert calculate_cost("openrouter", "vendor/model", 100000, 200000) == pytest.approx(1)
    for model in ("other/model", "vendor/bad", "vendor/missing", "vendor/absent"):
        assert resolve_pricing("openrouter", model) is None
    PricingRegistry.reset()
