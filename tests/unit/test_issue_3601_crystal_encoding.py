"""Crystallized memory must use UTF-8 regardless of the host locale."""

import builtins
import logging
import threading
from pathlib import Path
from unittest.mock import patch

import pytest

from plugins.hub.crystal_store import CrystalStore
from plugins.hub.migrate_crystallized import migrate_vault
from plugins.hub.vault import AgentVault


@pytest.fixture
def gbk_default(monkeypatch):
    original_read_text = Path.read_text
    original_open = builtins.open

    def read_text(path, encoding=None, errors=None):
        return original_read_text(path, encoding=encoding or "gbk", errors=errors)

    def open_file(file, mode="r", *args, **kwargs):
        if "b" not in mode and not args and kwargs.get("encoding") is None:
            kwargs["encoding"] = "gbk"
        return original_open(file, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_text)
    monkeypatch.setattr(builtins, "open", open_file)


def test_store_reads_utf8_chinese_under_gbk_default(tmp_path, gbk_default):
    CrystalStore(tmp_path).add_entry("中文知识：雪 🌟", manual_keywords=["中文"])
    entries = CrystalStore(tmp_path).get_all()
    assert len(entries) == 1
    assert entries[0].body == "中文知识：雪 🌟"
    assert CrystalStore(tmp_path).get_all()[0].body == entries[0].body


def test_invalid_utf8_reports_error_and_preserves_file(tmp_path, caplog):
    path = tmp_path / "crystallized.md"
    path.write_bytes(b"\xff")
    store = CrystalStore(tmp_path)
    with caplog.at_level(logging.WARNING), pytest.raises(UnicodeDecodeError):
        store.add_entry("new memory")
    assert "crystal_store read error" in caplog.text
    assert path.read_bytes() == b"\xff"


def test_empty_and_missing_store(tmp_path, gbk_default):
    assert CrystalStore(tmp_path).get_all() == []
    (tmp_path / "crystallized.md").write_bytes(b"")
    assert CrystalStore(tmp_path).get_all() == []


def test_raw_vault_read_and_write_utf8(tmp_path, gbk_default):
    vault = object.__new__(AgentVault)
    vault._crystal_path = tmp_path / "crystallized.md"
    vault._write_lock = threading.RLock()
    vault.save_crystallized("中文雪 🌟")
    vault.append_crystallized("新的知识 🌟")
    assert "中文雪 🌟" in vault.get_crystallized()
    assert "新的知识 🌟" in vault.get_crystallized()
    assert "新的知识 🌟" in vault._crystal_path.read_bytes().decode("utf-8")


def test_migration_reads_utf8_under_gbk_default(tmp_path, gbk_default):
    source = tmp_path / "global" / "coder"
    source.mkdir(parents=True)
    (source / "crystallized.md").write_bytes(
        "---\nid: crys-001\ndate: 2026-01-01\nkeywords: 中文\nsummary: 中文雪 🌟\n---\n内容 🌟\n".encode("utf-8")
    )
    with patch("plugins.hub.migrate_crystallized.get_global_vaults_dir", return_value=source.parent), patch(
        "plugins.hub.migrate_crystallized.get_vaults_dir", return_value=tmp_path / "project"
    ):
        assert migrate_vault("coder")["status"] == "already structured"
