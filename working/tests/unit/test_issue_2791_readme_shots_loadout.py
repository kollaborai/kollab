"""Pin README demo agents to names accepted by the current --llm resolver."""

import ast
import json
import sys
from pathlib import Path

from kollabor_ai.loadout_manager import LoadoutManager
from kollabor_ai.profile_manager import ProfileManager
from kollabor_config import ConfigService
from kollabor_config.config_utils import get_config_directory


def _seeded_config() -> dict:
    """Evaluate the config assignment used by the README shots runner."""
    repo_root = Path(__file__).resolve().parents[2]
    runner = repo_root / "scripts/readme_shots/run.py"
    tree = ast.parse(runner.read_text(encoding="utf-8"))
    assignment = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "config" for target in node.targets)
    )
    return eval(compile(ast.Expression(assignment.value), str(runner), "eval"), {
        "sys": sys,
        "repo_root": repo_root,
    })


def test_readme_shots_demo_agents_resolve_as_loadouts(tmp_path, monkeypatch):
    config = _seeded_config()
    monkeypatch.setenv("KOLLAB_RUNTIME_CHANNEL", "dev")
    monkeypatch.setenv("KOLLAB_RUNTIME_ORIGINAL_HOME", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path / ".kollab-dev"))
    config_path = get_config_directory() / "config.json"
    config_path.parent.mkdir(parents=True)
    config_path.write_text(json.dumps(config), encoding="utf-8")

    config_service = ConfigService(config_path, fast_mode=True)
    profile_manager = ProfileManager(config=config_service)
    for name in ("koordinator", "lapis", "claude-code", "codex-cli"):
        loadout, _suggestions = LoadoutManager(profile_manager).resolve(name)
        assert loadout is not None, f"--llm {name!r} is not a profile or loadout"
