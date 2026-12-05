"""Delayed PyPI visibility must not strand a release after one minute."""

from pathlib import Path

import pytest

from scripts import release_publish as release


def _package(tmp_path: Path, monkeypatch):
    artifact = tmp_path / "example-1.0-py3-none-any.whl"
    artifact.write_bytes(b"wheel")
    expected = {artifact.name: release.digest(artifact)}
    monkeypatch.setattr(release, "package_files", lambda *_: {"example": [artifact]})
    return artifact, expected


def test_verification_waits_for_visibility_after_several_minutes(tmp_path, monkeypatch):
    _, expected = _package(tmp_path, monkeypatch)
    requests = 0
    waits = []

    def pypi_files(*_):
        nonlocal requests
        requests += 1
        return expected if requests >= 37 else {}

    monkeypatch.setattr(release, "pypi_files", pypi_files)
    monkeypatch.setattr(release.time, "sleep", waits.append)

    release.verify_pypi(tmp_path, "1.0")

    assert requests == 37
    assert waits == [5] * 36


def test_verification_uses_injected_wait(tmp_path, monkeypatch):
    _, expected = _package(tmp_path, monkeypatch)
    responses = iter([{}, expected])
    monkeypatch.setattr(release, "pypi_files", lambda *_: next(responses))
    monkeypatch.setattr(
        release.time,
        "sleep",
        lambda _: pytest.fail("verify_pypi ignored the injected wait"),
    )
    waits = []

    release.verify_pypi(tmp_path, "1.0", wait=waits.append)

    assert waits == [5]


def test_verification_still_fails_for_a_missing_package(tmp_path, monkeypatch):
    _package(tmp_path, monkeypatch)
    requests = 0
    waits = []

    def pypi_files(*_):
        nonlocal requests
        requests += 1
        return {}

    monkeypatch.setattr(release, "pypi_files", pypi_files)
    monkeypatch.setattr(release.time, "sleep", waits.append)

    with pytest.raises(ValueError, match="PyPI publication incomplete: example"):
        release.verify_pypi(tmp_path, "1.0")

    assert requests == 60
    assert waits == [5] * 59
