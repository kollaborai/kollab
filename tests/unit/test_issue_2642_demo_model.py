"""The screenshot model stays silent outside its script except in review mode."""

import importlib.util
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "demo_model_issue_2642", ROOT / "scripts" / "readme_shots" / "demo_model.py"
)
demo_model = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(demo_model)


def test_unscripted_request_is_silent_without_review_workspace_flag(monkeypatch):
    monkeypatch.delenv("KOLLAB_DEMO_REVIEW_WORKSPACE", raising=False)

    assert demo_model.answer("/v1/chat/completions", {"messages": [{"role": "user", "content": "Hello"}]}) == ""


def test_unscripted_request_gets_review_workspace_reply_when_flag_is_set(monkeypatch):
    monkeypatch.setenv("KOLLAB_DEMO_REVIEW_WORKSPACE", "1")

    assert demo_model.answer("/v1/chat/completions", {"messages": [{"role": "user", "content": "Hello"}]}) == (
        "This is the scripted App Review workspace. I can explain the small "
        "checkout.py example; you can also inspect it in Files or try commands in Terminal."
    )
