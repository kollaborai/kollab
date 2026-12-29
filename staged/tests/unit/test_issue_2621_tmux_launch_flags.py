"""Keep the tmux launch spec consistent with model effort validation."""

import json
import shlex
from pathlib import Path

from kollabor.cli import parse_arguments
from kollabor_ai.profile_manager import ProfileManager, model_effort_refusal

SPEC = Path(__file__).resolve().parents[1] / "tmux/specs/llm_launch_flags.json"


def test_spec_start_has_no_model_effort_refusal(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(ProfileManager, "_detect_oauth_provider", lambda self: None)
    monkeypatch.setattr(ProfileManager, "_detect_env_provider", lambda self: None)
    spec = json.loads(SPEC.read_text())
    args = parse_arguments(plugin_classes=[], argv=shlex.split(spec["config"]["command"])[2:])
    profile = ProfileManager(cli_profile=args.llm).get_profile(args.llm)
    assert profile is not None
    refusal = model_effort_refusal(
        profile.get_effort_provider(), args.model, args.effort or profile.effort
    )
    assert refusal == "", refusal


def test_spec_rejects_fatal_error_in_first_capture():
    spec = json.loads(SPEC.read_text())
    steps = spec["steps"]
    capture = next(i for i, step in enumerate(steps) if step["action"] == "capture")
    next_section = next(
        i for i in range(capture + 1, len(steps)) if steps[i]["action"] == "section"
    )
    assert any(
        step["action"] == "assert_not_contains" and step["pattern"] == "Fatal error"
        for step in steps[capture + 1 : next_section]
    )
