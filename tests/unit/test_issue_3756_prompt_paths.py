"""Explicit prompt paths must not resolve to an unrelated basename."""

import pytest

from kollabor_config import config_utils


@pytest.fixture
def prompt_dirs(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    local = tmp_path / "local"
    global_dir = tmp_path / "global"
    for root, content in ((local, "local fallback"), (global_dir, "global fallback")):
        folder = root / "agents" / "default"
        folder.mkdir(parents=True)
        (folder / "prompt.md").write_text(content, encoding="utf-8")
    monkeypatch.setattr(config_utils, "get_local_config_directory_candidates", lambda: [local])
    monkeypatch.setattr(config_utils, "get_config_directory_candidates", lambda: [global_dir])
    monkeypatch.setattr(config_utils, "_cli_system_prompt_file", None)
    return tmp_path


@pytest.mark.parametrize("path", ["missing/prompt.md", "missing/prompt", "./prompt.md", "不存在/prompt.md"])
def test_missing_explicit_path_reports_failure(prompt_dirs, monkeypatch, path):
    monkeypatch.setattr(config_utils, "_cli_system_prompt_file", path)
    result = config_utils.get_system_prompt_content()
    assert "[SYSTEM PROMPT LOAD FAILURE]" in result
    assert path in result
    assert "fallback" not in result


@pytest.mark.parametrize("path", ["prompt", "prompt.md"])
def test_bare_name_still_finds_local_default(prompt_dirs, monkeypatch, path):
    monkeypatch.setattr(config_utils, "_cli_system_prompt_file", path)
    assert config_utils.get_system_prompt_content() == "local fallback"


def test_existing_relative_path_takes_precedence(prompt_dirs, monkeypatch):
    folder = prompt_dirs / "nested"
    folder.mkdir()
    (folder / "prompt.md").write_text("explicit prompt", encoding="utf-8")
    monkeypatch.setattr(config_utils, "_cli_system_prompt_file", "nested/prompt.md")
    assert config_utils.get_system_prompt_content() == "explicit prompt"


def test_missing_absolute_path_reports_failure(prompt_dirs, monkeypatch):
    monkeypatch.setattr(config_utils, "_cli_system_prompt_file", str(prompt_dirs / "missing" / "prompt.md"))
    assert "[SYSTEM PROMPT LOAD FAILURE]" in config_utils.get_system_prompt_content()
