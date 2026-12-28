"""The screenshot model stays silent outside its script."""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "demo_model_issue_2642", ROOT / "scripts" / "readme_shots" / "demo_model.py"
)
demo_model = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(demo_model)


def test_unscripted_request_is_silent():
    assert demo_model.answer("/v1/chat/completions", {"messages": [{"role": "user", "content": "Hello"}]}) == ""
