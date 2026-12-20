"""Plugin run token limits count uncached prompt tokens only (#2637)."""

import asyncio
import time

from kollabor_engine.plugin_agent_runs import _cost

from kollabor_ai.api_communication_service import APICommunicationService
from kollabor_config import plugin_runs


def test_cache_hits_do_not_count_against_the_run(tmp_path, monkeypatch):
    path = tmp_path / "runs.json"
    plugin_runs.add_row(path, {"run_id": "r1", "status": "running", "deadline": time.time() + 30,
                               "max_tokens": 2000, "input": 0, "output": 0})
    monkeypatch.setenv(plugin_runs.RUN_FILE_ENV, str(path))
    monkeypatch.setenv(plugin_runs.RUN_ID_ENV, "r1")

    async def fake(self, *args, **kwargs):
        self.last_token_usage = {"prompt_tokens": 37041, "completion_tokens": 200, "cache_read_tokens": 35712}
        return "hi"

    monkeypatch.setattr(APICommunicationService, "_call_llm", fake)
    service = APICommunicationService.__new__(APICommunicationService)
    assert asyncio.run(service.call_llm([])) == "hi"
    row = plugin_runs.read_row(path, "r1")
    assert (row["input"], row["cached"], row["output"], row["status"]) == (1329, 35712, 200, "running")


def test_cost_still_prices_cache_reads(monkeypatch):
    from kollabor_ai import usage_ledger
    from kollabor_ai.pricing_registry import ModelPricing

    pricing = ModelPricing(prompt_per_token=1.0, completion_per_token=2.0)
    monkeypatch.setattr(usage_ledger, "resolve_pricing", lambda *a: pricing)
    row = {"model": "m", "provider": "p", "input": 3, "cached": 10, "output": 4}
    assert _cost(row) == 3 + 8 + 10 * pricing.cache_discount


def test_fully_cached_run_still_has_a_cost(monkeypatch):
    from kollabor_ai import usage_ledger
    from kollabor_ai.pricing_registry import ModelPricing

    pricing = ModelPricing(prompt_per_token=1.0, completion_per_token=2.0)
    monkeypatch.setattr(usage_ledger, "resolve_pricing", lambda *a: pricing)
    assert _cost({"model": "m", "provider": "p", "input": 0, "cached": 10, "output": 0}) == 10 * pricing.cache_discount


def test_run_usage_reports_cached_tokens(tmp_path):
    from types import SimpleNamespace

    from kollabor_engine import plugin_agent_runs

    path = tmp_path / "run" / "runs.json"
    path.parent.mkdir()
    plugin_runs.add_row(path, {"run_id": "r1", "session_id": "s", "status": "running", "created_at": time.time(),
                               "deadline": time.time() + 30, "max_tokens": 10**6, "input": 0, "output": 0, "pid": 0})
    plugin_runs.RunGuard(path, "r1").add(37041, 200, cached=35712)
    plugin_runs.finish_row(path, "r1", "done")
    context = SimpleNamespace(data=tmp_path)
    usage = plugin_agent_runs.get_run(context, "r1")["usage"]
    assert (usage["input"], usage["cached"], usage["output"]) == (1329, 35712, 200)


def test_finished_cache_reads_do_not_count_against_daily_cap(tmp_path):
    import json

    from kollabor_engine.routes.plugins import _reconcile_finished_runs

    run = tmp_path / "run"
    path = run / "runs.json"
    run.mkdir()
    plugin_runs.add_row(path, {"run_id": "r1", "session_id": "s", "status": "running", "created_at": time.time(),
                               "deadline": time.time() + 30, "max_tokens": 10**6, "input": 0, "output": 0, "pid": 0})
    plugin_runs.RunGuard(path, "r1").add(37041, 200, cached=35712)
    plugin_runs.finish_row(path, "r1", "done")

    _reconcile_finished_runs(run)
    today = time.strftime("%Y-%m-%d", time.localtime())
    counter = json.loads((run / f"usage-{today}.json").read_text(encoding="utf-8"))
    assert counter["total"] == 1529
