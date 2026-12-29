import tomllib
from pathlib import Path


def test_release_version_bump_preserves_engine_dev_dependency_floor():
    project = tomllib.loads(
        Path("packages/kollabor-engine/pyproject.toml").read_text()
    )["project"]
    dev_requirements = project["optional-dependencies"]["dev"]

    assert "pytest-asyncio>=0.24.0" in dev_requirements
