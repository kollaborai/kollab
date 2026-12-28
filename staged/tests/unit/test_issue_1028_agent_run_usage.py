"""A plugin run reports its model, and a cost only when the model has a price (#1028)."""

from kollabor_config import plugin_runs
from kollabor_engine.plugin_agent_runs import _cost


def test_model_is_recorded_and_unpriced_is_none(tmp_path):
    path = tmp_path / "runs.json"
    plugin_runs.add_row(path, {"run_id": "a", "status": "running", "input": 0, "output": 0})
    guard = plugin_runs.RunGuard(path, "a")
    guard.add(10, 5, "no-such-model", "nobody")
    row = plugin_runs.read_row(path, "a")
    assert (row["model"], row["input"], row["output"]) == ("no-such-model", 10, 5)
    assert _cost(row) is None


def test_priced_model_costs_more_than_zero(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    from kollabor_ai.pricing_registry import ModelPricing
    from kollabor_ai import usage_ledger

    monkeypatch.setattr(usage_ledger, "resolve_pricing", lambda *a: ModelPricing(prompt_per_token=1.0, completion_per_token=2.0))
    assert _cost({"model": "m", "provider": "p", "input": 3, "output": 4}) == 11.0
