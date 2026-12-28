"""A bundled agent that a new version removed leaves no empty folder in the agent list (#3331)."""

import hashlib

from kollabor_agent.agent_manager import AgentManager
from kollabor_config import config_utils


def test_retired_agents_remove_only_empty_seed_directories(tmp_path, monkeypatch):
    home = tmp_path / "home"
    agents = home / ".kollab" / "agents"
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.chdir(tmp_path)
    hashes = {}
    for name in ("retired", "kept", "previously-empty", "linked"):
        hashes[name] = {"sections/prompt.md": {hashlib.sha256(b"seed").hexdigest()}}
        (agents / name / "sections").mkdir(parents=True)
    for name in ("retired", "kept"):
        (agents / name / "sections" / "prompt.md").write_bytes(b"seed")
    (agents / "kept" / "notes.md").write_text("mine")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "prompt.md").write_bytes(b"seed")
    (agents / "linked" / "sections").rmdir()
    (agents / "linked" / "sections").symlink_to(outside, target_is_directory=True)
    monkeypatch.setattr(config_utils, "_load_agent_seed_hashes", lambda: hashes)
    config_utils._sync_agent_seeds(bundle, agents)
    manager = AgentManager(project_path=tmp_path)
    names = manager.get_agent_names()
    assert "retired" not in names
    assert "previously-empty" not in names
    assert "kept" in names
    assert "linked" in names
    assert (agents / "kept" / "notes.md").read_text() == "mine"
    assert (outside / "prompt.md").read_bytes() == b"seed"
    assert (
        agents / ".seed-backup" / "retired" / "sections" / "prompt.md"
    ).read_bytes() == b"seed"
