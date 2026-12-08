"""The bundled session probes must run correctly under POSIX /bin/sh."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest


SECTION = (
    Path(__file__).resolve().parents[2]
    / "bundles/agents/_base/sections/01-session-context.md"
)
SHELLS = list(dict.fromkeys(path for path in ("/bin/sh", shutil.which("dash")) if path))


def command_for(heading: str) -> str:
    section = SECTION.read_text(encoding="utf-8")
    return section.split(f"{heading}:\n<trender>\n", 1)[1].split("\n</trender>", 1)[0]


def tools_path(tmp_path: Path, names: tuple[str, ...]) -> Path:
    directory = tmp_path / "bin"
    directory.mkdir()
    for name in names:
        target = shutil.which(name)
        assert target
        (directory / name).symlink_to(target)
    return directory


@pytest.mark.parametrize("shell", SHELLS)
def test_empty_workspace_does_not_call_kubectl(tmp_path, shell):
    tools = tools_path(tmp_path, ("ls", "wc", "tr"))
    marker = tmp_path / "called"
    kubectl = tools / "kubectl"
    kubectl.write_text('#!/bin/sh\nprintf called >> "$MARKER"\n', encoding="utf-8")
    kubectl.chmod(0o755)
    result = subprocess.run(
        [shell, "-c", command_for("kubernetes/k8s")], cwd=tmp_path,
        env={**os.environ, "PATH": str(tools), "MARKER": str(marker)},
        capture_output=True, text=True, timeout=5, check=True,
    )
    assert "no kubernetes configuration" in result.stdout
    assert not marker.exists()


@pytest.mark.parametrize("shell", SHELLS)
def test_missing_docker_is_not_treated_as_installed(tmp_path, shell):
    tools = tools_path(tmp_path, ("ls", "wc", "tr", "head", "grep"))
    (tmp_path / "docker-compose.yml").write_text("services:\n", encoding="utf-8")
    result = subprocess.run(
        [shell, "-c", command_for("docker environment")], cwd=tmp_path,
        env={**os.environ, "PATH": str(tools)},
        capture_output=True, text=True, timeout=5, check=True,
    )
    assert "docker compose detected" in result.stdout
    assert "running:" not in result.stdout
    assert "docker: not found" not in result.stderr


@pytest.mark.parametrize("shell", SHELLS)
def test_workspace_with_kubernetes_config_still_uses_kubectl(tmp_path, shell):
    tools = tools_path(tmp_path, ("ls", "wc", "tr"))
    (tmp_path / "k8s").mkdir()
    kubectl = tools / "kubectl"
    kubectl.write_text('#!/bin/sh\nprintf "example\\n"\n', encoding="utf-8")
    kubectl.chmod(0o755)
    result = subprocess.run(
        [shell, "-c", command_for("kubernetes/k8s")], cwd=tmp_path,
        env={**os.environ, "PATH": str(tools)},
        capture_output=True, text=True, timeout=5, check=True,
    )
    assert "kubernetes configs detected" in result.stdout
    assert "context: example" in result.stdout
    assert "namespaces: 1" in result.stdout
