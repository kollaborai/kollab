"""Stable release packaging receives the normalized version, not the tag."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def test_publishing_passes_bare_version_to_all_binary_packagers():
    workflow = yaml.safe_load((ROOT / ".github/workflows/publish.yml").read_text())
    validate = workflow["jobs"]["validate"]["outputs"]
    binaries = workflow["jobs"]["binaries"]["with"]
    assert validate["version"] == "${{ steps.source.outputs.version }}"
    assert binaries["version"] == "${{ needs.validate.outputs.version }}"
    assert binaries["source_ref"] == "${{ needs.validate.outputs.source_sha }}"
