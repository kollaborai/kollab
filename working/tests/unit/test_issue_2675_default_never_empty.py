"""#2675 review: the OpenAI default must never be an empty model name.

If ``provider_defaults.openai.default_model`` is missing from the bundled
catalog, every fallback (ChatGPT setup, pick_best_model, the default profile)
would otherwise save a Profile with an empty model.
"""

from kollabor_ai import model_registry
from kollabor_ai.oauth import openai_oauth


def test_default_model_is_never_empty_without_catalog_entry(monkeypatch):
    monkeypatch.setattr(model_registry, "resolve_default_model", lambda provider: None)
    assert model_registry.openai_default_model() == "gpt-6-luna"


def test_pick_best_model_never_returns_empty_without_catalog_entry(monkeypatch):
    monkeypatch.setattr(model_registry, "resolve_default_model", lambda provider: None)
    assert openai_oauth.pick_best_model([]) == "gpt-6-luna"
