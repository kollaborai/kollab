import json
import os
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cleanup_hub import cleanup_test_hub


class CleanupTestHubTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.home = self.base / "home"
        self.project = self.home / "project"
        self.home.mkdir()
        self.project.mkdir()
        self.socket_root = self.base / "sockets"
        self.key = "a1b2c3d4e5f6"
        self.socket_dir = self.socket_root / self.key
        self.socket_dir.mkdir(parents=True)
        self.presence = self.home / ".kollab" / "projects" / "project-id" / "hub" / "presence"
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
        with patch("cleanup_hub.project_socket_key", return_value=self.key), patch(
            "cleanup_hub.process_start_token", return_value="different-process"
        ):
            cleanup_test_hub(self.home, self.project, self.socket_root)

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
        self.cleanup()
        self.assertTrue(sock.exists())

    def test_preserves_symlink_socket(self):
        sock = self.socket_dir / "agent.sock"
        target = self.base / "foreign.sock"
        self.bind_socket(target)
        sock.symlink_to(target)
        self.record("agent", sock)
        self.cleanup()
        self.assertTrue(sock.is_symlink())
        self.assertTrue(target.exists())

    def test_rejects_path_traversal(self):
        sock = self.socket_root / "foreign" / "agent.sock"
        sock.parent.mkdir()
        self.bind_socket(sock)
        self.record("agent", self.socket_dir / ".." / "foreign" / "agent.sock")
        self.cleanup()
        self.assertTrue(sock.exists())

    def test_preserves_live_owner_and_malformed_record(self):
        sock = self.socket_dir / "live.sock"
        self.bind_socket(sock)
        self.record("live", sock)
        (self.presence / "bad.json").write_text("{")
        with patch("cleanup_hub.project_socket_key", return_value=self.key), patch(
            "cleanup_hub.process_start_token", return_value="old-process"
        ):
            cleanup_test_hub(self.home, self.project, self.socket_root)
        self.assertTrue(sock.exists())
        self.assertTrue((self.presence / "bad.json").exists())

    def test_missing_socket_is_harmless(self):
        self.record("gone", self.socket_dir / "gone.sock")
        self.cleanup()

    def test_uncertain_process_identity_and_interrupted_cleanup_preserve_evidence(self):
        sock = self.socket_dir / "uncertain.sock"
        self.bind_socket(sock)
        self.record("uncertain", sock)
        with patch("cleanup_hub.project_socket_key", return_value=self.key), patch(
            "cleanup_hub.process_start_token", return_value=None
        ):
            cleanup_test_hub(self.home, self.project, self.socket_root)
        self.assertTrue(sock.exists())
        self.assertTrue((self.presence / "uncertain.json").exists())


if __name__ == "__main__":
    unittest.main()
