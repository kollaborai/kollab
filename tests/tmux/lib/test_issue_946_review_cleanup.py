import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cleanup_hub import cleanup_test_hub, project_socket_key


class CleanupReviewRegressionTests(unittest.TestCase):
    def test_symlinked_hashed_socket_directory_preserves_foreign_presence(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            home = root / "home"
            project = home / "project"
            project.mkdir(parents=True)
            socket_root = root / "sockets"
            socket_root.mkdir()
            foreign = root / "foreign"
            presence = foreign / "presence"
            presence.mkdir(parents=True)
            (socket_root / project_socket_key(project)).symlink_to(
                foreign, target_is_directory=True
            )

            cleanup_test_hub(home, project, socket_root)

            self.assertTrue(presence.is_dir())

    def test_non_object_presence_record_is_preserved_as_uncertain(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            home = root / "home"
            project = home / "project"
            project.mkdir(parents=True)
            socket_root = root / "sockets"
            presence = socket_root / project_socket_key(project) / "presence"
            presence.mkdir(parents=True)
            record = presence / "bad.json"
            record.write_text(json.dumps([]), encoding="utf-8")

            with patch("cleanup_hub.process_start_token", return_value=False):
                result = cleanup_test_hub(home, project, socket_root)

            self.assertFalse(result)
            self.assertTrue(record.exists())


if __name__ == "__main__":
    unittest.main()
