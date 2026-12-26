import hashlib
import json
import os
import shutil
import stat
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from kollabor_agent.agent_manager import AgentManager
from kollabor_config import config_utils


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content.encode("utf-8"))


def _digest(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def test_seed_history_includes_current_bundled_agent_files() -> None:
    agents = Path(__file__).resolve().parents[2] / "bundles" / "agents"
    history = config_utils._load_agent_seed_hashes()
    assert history is not None

    missing: list[str] = []
    for agent in agents.iterdir():
        for relative, path in config_utils._agent_seed_files(agent).items():
            if path.name == ".DS_Store" or "__pycache__" in path.parts:
                continue
            # Git checkouts can seed the same text with either line ending.
            content = path.read_bytes().replace(b"\r\n", b"\n")
            assert len(content) * 2 < config_utils.AGENT_SEED_MAX_BYTES, path
            known = history.get(agent.name, {}).get(relative, set())
            for version in (content, content.replace(b"\n", b"\r\n")):
                if hashlib.sha256(version).hexdigest() not in known:
                    missing.append(f"{agent.name}/{relative}")
                    break
    assert not missing, (
        f"Missing agent seed hashes: {sorted(missing)}. "
        "Run: python scripts/build_seed_hashes.py agents"
    )


@pytest.fixture
def agent_seed_layout(tmp_path, monkeypatch):
    bundle_root = tmp_path / "site-packages" / "bundles"
    bundled_agent = bundle_root / "agents" / "tech-dude"
    data_dir = bundle_root / "data"
    config_dir = tmp_path / "home" / ".kollab"
    workspace = tmp_path / "workspace"
    workspace.mkdir()

    bundled_files = {
        "system_prompt.md": "Prompt v2\n",
        "agent.json": '{"description":"Bundled v2"}\n',
        "sections/00-header.md": "Header v2\n",
        "sections/custom.md": "Bundled custom v2\n",
        "sections/stable.md": "Stable v2\n",
        "sections/added.md": "Added file\n",
    }
    known_versions = {
        "system_prompt.md": ["Prompt v1\n"],
        "agent.json": ['{"description":"Bundled v1"}\n'],
        "sections/00-header.md": ["Header v1\n"],
        "sections/custom.md": ["Bundled custom v1\n"],
        "sections/stable.md": [],
        "sections/added.md": [],
        "sections/removed.md": ["Removed seed\n"],
    }
    for relative, content in bundled_files.items():
        _write(bundled_agent / relative, content)
    seed_hashes = {
        "tech-dude": {
            relative: (
                [
                    _digest(version)
                    for version in [*history, bundled_files.get(relative, "")]
                ]
                if relative in bundled_files
                else [_digest(version) for version in history]
            )
            for relative, history in known_versions.items()
        }
    }
    _write(data_dir / "agent-seed-hashes.json", json.dumps(seed_hashes))
    _write(data_dir / "skill-seed-hashes.json", "{}")

    global_agent = config_dir / "agents" / "tech-dude"
    global_files = {
        "system_prompt.md": "Prompt v1\n",
        "agent.json": '{"description":"Bundled v1"}\n',
        "sections/00-header.md": "Header v1\n",
        "sections/custom.md": "Hand-edited custom\n",
        "sections/stable.md": "Stable v2\n",
        "sections/removed.md": "Removed seed\n",
    }
    for relative, content in global_files.items():
        _write(global_agent / relative, content)

    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    monkeypatch.chdir(workspace)
    monkeypatch.setattr(config_utils, "get_config_directory", lambda: config_dir)
    monkeypatch.setattr(
        config_utils,
        "_get_bundled_dir",
        lambda name: bundle_root / name,
    )
    monkeypatch.setattr(config_utils, "get_bundled_skills_dir", lambda: None)

    return SimpleNamespace(
        bundle_root=bundle_root,
        config_dir=config_dir,
        global_agent=global_agent,
        workspace=workspace,
    )


def test_startup_updates_seeded_files_and_retires_removed_files(
    agent_seed_layout, caplog
):
    layout = agent_seed_layout

    config_utils.initialize_system_prompt()

    assert (layout.global_agent / "system_prompt.md").read_text(
        encoding="utf-8"
    ) == "Prompt v2\n"
    assert (layout.global_agent / "agent.json").read_text(
        encoding="utf-8"
    ) == '{"description":"Bundled v2"}\n'
    assert (layout.global_agent / "sections/00-header.md").read_text(
        encoding="utf-8"
    ) == "Header v2\n"
    assert (layout.global_agent / "sections/stable.md").read_text(
        encoding="utf-8"
    ) == "Stable v2\n"
    assert (layout.global_agent / "sections/added.md").read_text(
        encoding="utf-8"
    ) == "Added file\n"

    custom_file = layout.global_agent / "sections/custom.md"
    assert custom_file.read_text(encoding="utf-8") == "Hand-edited custom\n"
    assert any(str(custom_file) in record.getMessage() for record in caplog.records)
    assert not (layout.global_agent / "sections/removed.md").exists()

    backup = layout.config_dir / "agents" / ".seed-backup" / "tech-dude"
    expected_backups = {
        "system_prompt.md": "Prompt v1\n",
        "agent.json": '{"description":"Bundled v1"}\n',
        "sections/00-header.md": "Header v1\n",
        "sections/removed.md": "Removed seed\n",
    }
    for relative, content in expected_backups.items():
        assert (backup / relative).read_text(encoding="utf-8") == content

    manager = AgentManager(project_path=layout.workspace)
    assert manager.find_agent_dir("tech-dude") == (layout.global_agent, "global")
    assert manager.get_agent("tech-dude").directory == layout.global_agent

    backed_up = {
        path.relative_to(backup).as_posix(): path.read_text(encoding="utf-8")
        for path in backup.rglob("*")
        if path.is_file()
    }
    config_utils.initialize_system_prompt()
    assert {
        path.relative_to(backup).as_posix(): path.read_text(encoding="utf-8")
        for path in backup.rglob("*")
        if path.is_file()
    } == backed_up


def test_existing_backup_is_preserved_and_updated_seed_gets_unique_name(
    agent_seed_layout,
):
    layout = agent_seed_layout
    backup = layout.config_dir / "agents" / ".seed-backup" / "tech-dude"
    _write(backup / "system_prompt.md", "Earlier backup\n")

    config_utils.initialize_system_prompt()

    assert (backup / "system_prompt.md").read_text(
        encoding="utf-8"
    ) == "Earlier backup\n"
    siblings = list(backup.glob("system_prompt.md-*"))
    assert len(siblings) == 1
    assert siblings[0].read_text(encoding="utf-8") == "Prompt v1\n"
    assert (layout.global_agent / "system_prompt.md").read_text(
        encoding="utf-8"
    ) == "Prompt v2\n"


def test_removed_agent_retires_known_files_but_keeps_user_files(agent_seed_layout):
    layout = agent_seed_layout
    bundled_agent = layout.bundle_root / "agents" / "tech-dude"
    bundled_agent.rename(layout.bundle_root / "agents" / "removed-agent")
    user_file = layout.global_agent / "notes.md"
    _write(user_file, "User note\n")

    config_utils.initialize_system_prompt()

    backup = layout.config_dir / "agents" / ".seed-backup" / "tech-dude"
    assert not (layout.global_agent / "system_prompt.md").exists()
    assert (backup / "system_prompt.md").read_text(encoding="utf-8") == "Prompt v1\n"
    assert user_file.read_text(encoding="utf-8") == "User note\n"


def test_unreadable_seed_hashes_preserve_existing_files(agent_seed_layout, caplog):
    layout = agent_seed_layout
    hash_file = layout.bundle_root / "data" / "agent-seed-hashes.json"
    _write(hash_file, '{"tech-dude":{"system_prompt.md":"not-a-hash-list"}}')

    config_utils.initialize_system_prompt()

    assert (layout.global_agent / "system_prompt.md").read_text(
        encoding="utf-8"
    ) == "Prompt v1\n"
    assert (layout.global_agent / "sections/added.md").read_text(
        encoding="utf-8"
    ) == "Added file\n"
    assert not (layout.config_dir / "agents" / ".seed-backup").exists()
    assert any(
        "Agent seed hashes unreadable" in record.getMessage()
        for record in caplog.records
    )


def test_unsafe_seed_hash_path_preserves_existing_files(agent_seed_layout, caplog):
    layout = agent_seed_layout
    hash_file = layout.bundle_root / "data" / "agent-seed-hashes.json"
    _write(
        hash_file,
        json.dumps({"tech-dude": {"C:/outside.md": [_digest("Prompt v1\n")]}}),
    )

    config_utils.initialize_system_prompt()

    assert (layout.global_agent / "system_prompt.md").read_text(
        encoding="utf-8"
    ) == "Prompt v1\n"
    assert not (layout.config_dir / "agents" / ".seed-backup").exists()
    assert any(
        "Agent seed hashes unreadable" in record.getMessage()
        for record in caplog.records
    )


def test_failed_update_restores_the_original_seed_file(agent_seed_layout, monkeypatch):
    layout = agent_seed_layout
    original_copy = config_utils._copy_file_if_missing

    def fail_updated_prompt(source, target, *, directory_fd=None):
        if source.read_text(encoding="utf-8") == "Prompt v2\n":
            raise OSError("simulated publish failure")
        return original_copy(source, target, directory_fd=directory_fd)

    monkeypatch.setattr(config_utils, "_copy_file_if_missing", fail_updated_prompt)

    config_utils.initialize_system_prompt()

    assert (layout.global_agent / "system_prompt.md").read_text(
        encoding="utf-8"
    ) == "Prompt v1\n"
    assert not (
        layout.config_dir / "agents" / ".seed-backup" / "tech-dude" / "system_prompt.md"
    ).exists()


def test_oversized_global_file_is_preserved_without_being_read(
    agent_seed_layout, monkeypatch, caplog
):
    layout = agent_seed_layout
    prompt = layout.global_agent / "system_prompt.md"
    oversized = 64 * 1024 * 1024
    with prompt.open("wb") as stream:
        stream.seek(oversized - 1)
        stream.write(b"x")
    hashed_sizes: list[int] = []
    file_digest = hashlib.file_digest

    def record_size(stream, name):
        hashed_sizes.append(os.fstat(stream.fileno()).st_size)
        return file_digest(stream, name)

    monkeypatch.setattr(config_utils.hashlib, "file_digest", record_size)

    config_utils.initialize_system_prompt()

    assert hashed_sizes and max(hashed_sizes) < oversized
    assert prompt.stat().st_size == oversized
    assert any(str(prompt) in record.getMessage() for record in caplog.records)
    assert (layout.global_agent / "sections/00-header.md").read_text(
        encoding="utf-8"
    ) == "Header v2\n"


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs named pipes")
def test_global_file_swapped_for_a_fifo_does_not_block_startup(
    agent_seed_layout, monkeypatch
):
    prompt = agent_seed_layout.global_agent / "system_prompt.md"
    real_open = os.open

    def swap_then_open(path, flags, *args, **kwargs):
        if Path(path) == prompt:
            prompt.unlink()
            os.mkfifo(prompt)
            assert flags & os.O_NONBLOCK, "opening the FIFO would block startup"
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(config_utils.os, "open", swap_then_open)

    assert config_utils._seed_file_sha256(prompt) is None
    assert stat.S_ISFIFO(prompt.lstat().st_mode)


def test_newer_bundle_wins_when_two_versions_start_together(
    agent_seed_layout, tmp_path, monkeypatch
):
    layout = agent_seed_layout
    newer_root = tmp_path / "newer" / "bundles"
    shutil.copytree(layout.bundle_root, newer_root)
    _write(newer_root / "agents" / "tech-dude" / "system_prompt.md", "Prompt v3\n")
    hash_file = newer_root / "data" / "agent-seed-hashes.json"
    hashes = json.loads(hash_file.read_text(encoding="utf-8"))
    hashes["tech-dude"]["system_prompt.md"].append(_digest("Prompt v3\n"))
    _write(hash_file, json.dumps(hashes))

    roots = {"older": layout.bundle_root, "newer": newer_root}
    monkeypatch.setattr(
        config_utils,
        "_get_bundled_dir",
        lambda name: roots[threading.current_thread().name] / name,
    )
    older_moved_prompt = threading.Event()
    newer_waits_or_scanned = threading.Event()
    older_finished = threading.Event()
    original_copy = config_utils._copy_file_if_missing
    original_sync = config_utils._sync_agent_seed_files
    original_try_lock = getattr(config_utils, "try_lock", None)

    def pause_older_publish(source, target, *, directory_fd=None):
        if threading.current_thread().name == "older" and target.name == (
            "system_prompt.md"
        ):
            older_moved_prompt.set()
            assert newer_waits_or_scanned.wait(30)
        return original_copy(source, target, directory_fd=directory_fd)

    def pause_newer_after_scan(*args):
        result = original_sync(*args)
        if threading.current_thread().name == "newer":
            newer_waits_or_scanned.set()
            assert older_finished.wait(30)
        return result

    def report_busy_lock(fd):
        held = original_try_lock(fd)
        if not held:
            newer_waits_or_scanned.set()
        return held

    def start_older():
        config_utils.initialize_system_prompt()
        older_finished.set()

    monkeypatch.setattr(config_utils, "_copy_file_if_missing", pause_older_publish)
    monkeypatch.setattr(config_utils, "_sync_agent_seed_files", pause_newer_after_scan)
    monkeypatch.setattr(config_utils, "try_lock", report_busy_lock, raising=False)
    older = threading.Thread(target=start_older, name="older", daemon=True)
    newer = threading.Thread(
        target=config_utils.initialize_system_prompt, name="newer", daemon=True
    )

    older.start()
    assert older_moved_prompt.wait(30)
    newer.start()
    older.join(60)
    newer.join(60)

    assert not older.is_alive() and not newer.is_alive()
    assert (layout.global_agent / "system_prompt.md").read_text(
        encoding="utf-8"
    ) == "Prompt v3\n"


def test_startup_skips_the_sync_when_another_process_keeps_the_lock(
    agent_seed_layout, monkeypatch, caplog
):
    layout = agent_seed_layout
    monkeypatch.setattr(config_utils, "try_lock", lambda fd: False, raising=False)
    monkeypatch.setattr(config_utils, "AGENT_SEED_LOCK_SECONDS", 0, raising=False)

    config_utils.initialize_system_prompt()

    assert (layout.global_agent / "system_prompt.md").read_text(
        encoding="utf-8"
    ) == "Prompt v1\n"
    assert any("Skipping agent seed sync" in r.getMessage() for r in caplog.records)


def test_linked_global_seed_is_preserved(agent_seed_layout, tmp_path):
    layout = agent_seed_layout
    prompt = layout.global_agent / "system_prompt.md"
    prompt.unlink()
    outside = tmp_path / "outside-prompt.md"
    _write(outside, "Linked user prompt\n")
    try:
        prompt.symlink_to(outside)
    except (NotImplementedError, OSError) as exc:
        pytest.skip(f"symlink creation unavailable: {exc}")

    config_utils.initialize_system_prompt()

    assert prompt.is_symlink()
    assert outside.read_text(encoding="utf-8") == "Linked user prompt\n"
    assert not (
        layout.config_dir / "agents" / ".seed-backup" / "tech-dude" / "system_prompt.md"
    ).exists()


def test_linked_bundled_agent_is_not_treated_as_removed(agent_seed_layout, tmp_path):
    layout = agent_seed_layout
    bundled_agent = layout.bundle_root / "agents" / "tech-dude"
    target = tmp_path / "linked-bundle-agent"
    bundled_agent.rename(target)
    try:
        bundled_agent.symlink_to(target, target_is_directory=True)
    except (NotImplementedError, OSError) as exc:
        pytest.skip(f"symlink creation unavailable: {exc}")

    config_utils.initialize_system_prompt()

    assert (layout.global_agent / "system_prompt.md").read_text(
        encoding="utf-8"
    ) == "Prompt v1\n"
    assert not (layout.config_dir / "agents" / ".seed-backup").exists()
