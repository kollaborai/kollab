"""Private, process-exclusive recovery records contain no OAuth credentials."""

import json
import os
import stat
import subprocess
import sys

import kollabor_engine.mcp_recovery_journal as journal_module
import pytest
from kollabor_engine.mcp_recovery_journal import MCPRecoveryJournal, RecoveryJournalError

pytestmark = pytest.mark.skipif(os.name == "nt", reason="Windows directory durability is not implemented")

OPERATION = "a" * 32
DIGEST = "b" * 64
SERVICE = "c" * 64


def reserve(journal, operation=OPERATION):
    journal.reserve(operation, "session-one", "d" * 64, "agent-one", 123, 1234.5, SERVICE)


def test_durable_reservation_and_cleanup_order(tmp_path):
    directory = tmp_path / "journal"
    with MCPRecoveryJournal(directory) as journal:
        reserve(journal)
        journal.mark_mailbox_arming(OPERATION, DIGEST)
        with pytest.raises(RecoveryJournalError):
            journal.finish(OPERATION)
        journal.confirm_daemon_settled(OPERATION)
        with pytest.raises(RecoveryJournalError):
            journal.finish(OPERATION)
    with MCPRecoveryJournal(directory) as journal:
        record = journal.snapshot()[0]
        assert record["operation_id"] == OPERATION
        assert record["state_digest"] == DIGEST
        assert record["daemon_settled"] is True
        assert record["mailbox_settled"] is False
        journal.confirm_mailbox_settled(OPERATION)
        journal.finish(OPERATION)
        assert journal.snapshot() == []
    content = (directory / "journal.json").read_text()
    assert "fixture-code" not in content and "fixture-token" not in content
    if os.name != "nt":
        assert (directory.stat().st_mode & 0o777) == 0o700
        assert ((directory / "journal.json").stat().st_mode & 0o777) == 0o600


def test_busy_process_cannot_claim_or_modify_journal(tmp_path):
    directory = tmp_path / "journal"
    script = """
import sys
from pathlib import Path
from kollabor_engine.mcp_recovery_journal import MCPRecoveryJournal, RecoveryJournalError
try:
    with MCPRecoveryJournal(Path(sys.argv[1])):
        print('claimed')
except RecoveryJournalError:
    print('busy')
"""
    with MCPRecoveryJournal(directory) as journal:
        reserve(journal)
        result = subprocess.run(
            [sys.executable, "-c", script, str(directory)], capture_output=True, text=True, check=True, timeout=30,
        )
        assert result.stdout.strip() == "busy"
        assert len(journal.snapshot()) == 1
    with MCPRecoveryJournal(directory) as journal:
        assert len(journal.snapshot()) == 1


@pytest.mark.parametrize("contents", [b"not-json", b'{"version":1,"records":[],"records":[]}', b"x" * 131073])
def test_damaged_file_is_preserved_and_blocks_claim(tmp_path, contents):
    directory = tmp_path / "journal"
    directory.mkdir(mode=0o700)
    path = directory / "journal.json"
    path.write_bytes(contents)
    path.chmod(0o600)
    with pytest.raises(RecoveryJournalError):
        with MCPRecoveryJournal(directory):
            pass
    assert path.read_bytes() == contents


@pytest.mark.skipif(os.name == "nt", reason="POSIX link behavior")
@pytest.mark.parametrize("kind", ["symbolic", "hard"])
def test_linked_state_file_is_rejected_without_touching_target(tmp_path, kind):
    directory = tmp_path / "journal"
    directory.mkdir(mode=0o700)
    target = tmp_path / "untouched"
    target.write_text("keep me")
    target.chmod(0o600)
    path = directory / "journal.json"
    if kind == "symbolic":
        path.symlink_to(target)
    else:
        os.link(target, path)
    with pytest.raises(RecoveryJournalError):
        with MCPRecoveryJournal(directory):
            pass
    assert target.read_text() == "keep me"


def test_invalid_or_duplicate_records_do_not_overwrite_existing_state(tmp_path):
    with MCPRecoveryJournal(tmp_path / "journal") as journal:
        reserve(journal)
        previous = journal.snapshot()
        with pytest.raises(RecoveryJournalError):
            reserve(journal)
        with pytest.raises(RecoveryJournalError):
            journal.mark_mailbox_arming(OPERATION, "https://example.invalid/?token=secret")
        assert journal.snapshot() == previous
        assert "secret" not in json.dumps(journal.snapshot())


def test_changed_state_stops_recovery_without_overwriting_it(tmp_path):
    directory = tmp_path / "journal"
    with MCPRecoveryJournal(directory) as journal:
        reserve(journal)
        path = directory / "journal.json"
        path.write_text("external change")
        with pytest.raises(RecoveryJournalError):
            journal.snapshot()
        with pytest.raises(RecoveryJournalError):
            journal.confirm_daemon_settled(OPERATION)
        assert path.read_text() == "external change"


def test_replaced_directory_stops_writes_without_touching_replacement(tmp_path):
    directory = tmp_path / "journal"
    with MCPRecoveryJournal(directory) as journal:
        reserve(journal)
        directory.rename(tmp_path / "moved")
        directory.mkdir(mode=0o700)
        (directory / "journal.json").write_text("leave replacement alone")
        with pytest.raises(RecoveryJournalError):
            journal.confirm_daemon_settled(OPERATION)
        assert (directory / "journal.json").read_text() == "leave replacement alone"


def test_failed_directory_sync_requires_reopen_before_deciding(tmp_path, monkeypatch):
    directory = tmp_path / "journal"
    real_fsync = os.fsync

    def fail_directory(fd):
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            raise OSError("fixture sync failure")
        real_fsync(fd)

    with MCPRecoveryJournal(directory) as journal:
        with monkeypatch.context() as scoped:
            scoped.setattr(journal_module.os, "fsync", fail_directory)
            with pytest.raises(RecoveryJournalError):
                reserve(journal)
        with pytest.raises(RecoveryJournalError):
            journal.snapshot()
    with MCPRecoveryJournal(directory) as journal:
        assert journal.snapshot()[0]["operation_id"] == OPERATION


def test_temporary_name_collision_never_removes_existing_file(tmp_path, monkeypatch):
    directory = tmp_path / "journal"
    with MCPRecoveryJournal(directory) as journal:
        existing = directory / (".journal-" + "e" * 32 + ".tmp")
        existing.write_text("keep me")
        monkeypatch.setattr(journal_module.secrets, "token_hex", lambda _length: "e" * 32)
        with pytest.raises(RecoveryJournalError):
            reserve(journal)
        assert existing.read_text() == "keep me"


def test_process_exit_preserves_reserved_operation(tmp_path):
    directory = tmp_path / "journal"
    script = """
import os, sys
from pathlib import Path
from kollabor_engine.mcp_recovery_journal import MCPRecoveryJournal
journal = MCPRecoveryJournal(Path(sys.argv[1]))
journal.__enter__()
journal.reserve('a' * 32, 'session-one', 'd' * 64, 'agent-one', 123, 1234.5, 'c' * 64)
os._exit(0)
"""
    subprocess.run([sys.executable, "-c", script, str(directory)], check=True, timeout=30)
    with MCPRecoveryJournal(directory) as journal:
        assert journal.snapshot()[0]["operation_id"] == OPERATION


def test_capacity_and_mailbox_settlement_are_bounded(tmp_path, monkeypatch):
    monkeypatch.setattr(journal_module, "_MAX_RECORDS", 2)
    with MCPRecoveryJournal(tmp_path / "journal") as journal:
        reserve(journal)
        reserve(journal, "b" * 32)
        with pytest.raises(RecoveryJournalError):
            reserve(journal, "c" * 32)
        journal.mark_mailbox_arming(OPERATION, DIGEST)
        journal.mark_mailbox_arming(OPERATION, DIGEST)
        journal.confirm_mailbox_settled(OPERATION)
        with pytest.raises(RecoveryJournalError):
            journal.mark_mailbox_arming(OPERATION, DIGEST)
        assert len(journal.snapshot()) == 2
