"""Packages that serve HTTP with FastAPI keep opentelemetry-api below 1.46 (#1954).

opentelemetry-api 1.46.0 changed ``_logs.get_logger`` to one positional argument;
FastAPI 0.165.1 calls it with three, so every request raises a TypeError.
"""

import tomllib
from pathlib import Path

import pytest
from packaging.requirements import Requirement
from packaging.version import Version

REPO = Path(__file__).resolve().parents[2]
PYPROJECTS = sorted([REPO / "pyproject.toml", *REPO.glob("packages/*/pyproject.toml")])


def _requirements(pyproject: Path) -> dict[str, Requirement]:
    project = tomllib.loads(pyproject.read_text(encoding="utf-8")).get("project", {})
    parsed = (Requirement(item) for item in project.get("dependencies", []))
    return {requirement.name.lower(): requirement for requirement in parsed}


FASTAPI_PACKAGES = [path for path in PYPROJECTS if "fastapi" in _requirements(path)]


def test_some_package_depends_on_fastapi():
    assert FASTAPI_PACKAGES


@pytest.mark.parametrize(
    "pyproject", FASTAPI_PACKAGES, ids=lambda path: path.parent.name
)
def test_fastapi_packages_exclude_the_breaking_opentelemetry_release(pyproject):
    requirement = _requirements(pyproject).get("opentelemetry-api")

    assert requirement is not None, "opentelemetry-api must be bounded next to fastapi"
    assert not requirement.specifier.contains(Version("1.46.0"))
    assert requirement.specifier.contains(Version("1.45.3"))


def test_the_lock_holds_a_working_opentelemetry_release():
    lock = tomllib.loads((REPO / "uv.lock").read_text(encoding="utf-8"))
    versions = [
        Version(package["version"])
        for package in lock["package"]
        if package["name"] == "opentelemetry-api"
    ]

    assert versions and all(version < Version("1.46") for version in versions)
