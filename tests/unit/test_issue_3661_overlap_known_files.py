"""The overlap check reads its files from a repository that GitHub has repacked (#3661)."""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "pr_overlap_detector_3661",
    Path(__file__).resolve().parents[2] / ".github/scripts/pr_overlap_detector.py",
)
assert SPEC and SPEC.loader
detector = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(detector)

HISTORY = """\
commit refs/heads/main
mark :1
committer t <t@example.invalid> 0 +0000
data 0
M 100644 inline shared.py
data 8
one
two

commit refs/pull/1/head
committer t <t@example.invalid> 0 +0000
data 0
from :1
M 100644 inline shared.py
data 8
one
TWO

commit refs/pull/2/head
committer t <t@example.invalid> 0 +0000
data 0
from :1
M 100644 inline shared.py
data 8
ONE
two

"""


def test_changes_are_read_from_a_repository_with_a_bitmap_index(tmp_path, monkeypatch):
    # With a bitmap index the server knows every file of a commit. It then leaves
    # out the files of all commits that the other side says it already has.
    for argv, text in (
        (["init", "-q", "--bare", "-b", "main"], None),
        (["config", "uploadpack.allowFilter", "true"], None),
        (["config", "uploadpack.allowAnySHA1InWant", "true"], None),
        (["fast-import", "--quiet"], HISTORY),
        (["repack", "-a", "-d", "-q", "--write-bitmap-index"], None),
    ):
        subprocess.run(
            ["git", "-C", str(tmp_path), *argv], input=text, text=True, check=True
        )
    monkeypatch.setattr(detector, "_repository_url", lambda _repo: tmp_path.as_uri())
    pulls = [{"number": number, "base": {"ref": "main"}} for number in (1, 2)]

    detector._load_changes("owner/repo", pulls)

    assert [pull["files"] for pull in pulls] == [
        [{"filename": "shared.py", "patch": "@@ -1,2 +1,2 @@\n one\n-two\n+TWO\n"}],
        [{"filename": "shared.py", "patch": "@@ -1,2 +1,2 @@\n-one\n+ONE\n two\n"}],
    ]
