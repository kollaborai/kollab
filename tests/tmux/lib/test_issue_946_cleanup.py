import json
import socket
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cleanup_hub import cleanup_test_hub, process_start_token, project_socket_key


class CleanupTestHubTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.home = self.base / "home"
        self.project = self.home / "project"
        self.home.mkdir()
        self.project.mkdir()
        self.socket_root = self.base / "sockets"
        self.key = project_socket_key(self.project)
        self.socket_dir = self.socket_root / self.key
        self.socket_dir.mkdir(parents=True)
        self.presence = self.socket_dir / "presence"
        self.presence.mkdir(parents=True)

    def tearDown(self):
        self.temp.cleanup()

    def record(self, name, sock, pid=4321, token="old-process"):
        path = self.presence / f"{name}.json"
        path.write_text(json.dumps({"socket_path": str(sock), "pid": pid, "start_token": token}))
        return path

    def bind_socket(self, path):
        sock = socket.socket(socket.AF_UNIX)
        sock.bind(str(path))
        sock.close()

    def cleanup(self):
        with patch("cleanup_hub.process_start_token", return_value=False):
            return cleanup_test_hub(self.home, self.project, self.socket_root)

    def test_macos_missing_process_is_proven_gone(self):
        import psutil

        with patch("cleanup_hub.sys.platform", "darwin"), patch(
            "psutil.Process", side_effect=psutil.NoSuchProcess(4321)
        ):
            self.assertIs(process_start_token(4321), False)

    def test_removes_owned_stale_socket_and_empty_directory(self):
        sock = self.socket_dir / "agent.sock"
        self.bind_socket(sock)
        self.record("agent", sock)
        self.cleanup()
        self.assertFalse(sock.exists())
        self.assertFalse(self.socket_dir.exists())

    def test_preserves_unrelated_live_socket(self):
        other = self.socket_root / "foreign"
        other.mkdir()
        sock = other / "agent.sock"
        self.bind_socket(sock)
        self.record("agent", sock)
        self.assertFalse(self.cleanup())
        self.assertTrue(sock.exists())

    def test_preserves_symlink_socket(self):
        sock = self.socket_dir / "agent.sock"
        target = self.base / "foreign.sock"
        self.bind_socket(target)
        sock.symlink_to(target)
        self.record("agent", sock)
        self.assertFalse(self.cleanup())
        self.assertTrue(sock.is_symlink())
        self.assertTrue(target.exists())

    def test_preserves_records_reached_through_symlinked_home_parent(self):
        project_name = (
            str(self.project.resolve()).replace("/", "_").replace("\\", "_").lstrip("_")
        )
        external_presence = self.base / "external" / "projects" / project_name / "hub" / "presence"
        external_presence.mkdir(parents=True)
        sock = self.socket_dir / "gone.sock"
        record = external_presence / "stale.json"
        record.write_text(
            json.dumps(
                {"socket_path": str(sock), "pid": 4321, "start_token": "old-process"}
            )
        )
        (self.home / ".kollab").symlink_to(self.base / "external", target_is_directory=True)

        with patch("cleanup_hub.process_start_token", return_value=False):
            cleanup_test_hub(self.home, self.project, self.socket_root)
        self.assertTrue(record.exists(), "cleanup followed a symlinked HOME parent")

    def test_rejects_path_traversal(self):
        sock = self.socket_root / "foreign" / "agent.sock"
        sock.parent.mkdir()
        self.bind_socket(sock)
        self.record("agent", self.socket_dir / ".." / "foreign" / "agent.sock")
        self.assertFalse(self.cleanup())
        self.assertTrue(sock.exists())

    def test_preserves_live_owner_and_malformed_record(self):
        sock = self.socket_dir / "live.sock"
        self.bind_socket(sock)
        self.record("live", sock)
        (self.presence / "bad.json").write_text("{")
        with patch("cleanup_hub.process_start_token", return_value="old-process"):
            self.assertFalse(
                cleanup_test_hub(self.home, self.project, self.socket_root)
            )
        self.assertTrue(sock.exists())
        self.assertTrue((self.presence / "bad.json").exists())

    def test_preserves_socket_when_pid_has_been_reused(self):
        sock = self.socket_dir / "reused.sock"
        self.bind_socket(sock)
        record = self.record("reused", sock, token="old-process")
        with patch("cleanup_hub.process_start_token", return_value="reused-live-process"):
            self.assertFalse(
                cleanup_test_hub(self.home, self.project, self.socket_root)
            )
        self.assertTrue(sock.exists())
        self.assertTrue(record.exists())

    def test_missing_socket_is_harmless(self):
        record = self.record("gone", self.socket_dir / "gone.sock")
        self.assertTrue(self.cleanup())
        self.assertFalse(record.exists())

    def test_uncertain_process_identity_and_interrupted_cleanup_preserve_evidence(self):
        sock = self.socket_dir / "uncertain.sock"
        self.bind_socket(sock)
        self.record("uncertain", sock)
        with patch("cleanup_hub.process_start_token", return_value=None):
            self.assertFalse(
                cleanup_test_hub(self.home, self.project, self.socket_root)
            )
        self.assertTrue(sock.exists())
        self.assertTrue((self.presence / "uncertain.json").exists())

    def test_unlink_interruption_preserves_record(self):
        sock = self.socket_dir / "interrupted.sock"
        self.bind_socket(sock)
        record = self.record("interrupted", sock)
        with patch("cleanup_hub.process_start_token", return_value=False), patch(
            "pathlib.Path.unlink", side_effect=OSError("interrupted")
        ):
            self.assertFalse(
                cleanup_test_hub(self.home, self.project, self.socket_root)
            )
        self.assertTrue(sock.exists())
        self.assertTrue(record.exists())


if __name__ == "__main__":
    unittest.main()
