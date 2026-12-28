#!/usr/bin/env python3
"""Setuptools hooks that preserve source provenance in built artifacts."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py
from setuptools.command.sdist import sdist

ROOT = Path(__file__).resolve().parent
_BUILD_INFO = Path("kollabor") / "_build_info.py"


# Build isolation does not put the project itself on sys.path yet. Load the
# standalone helpers by path so the hooks can run before installation.
def _load_helper(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path.relative_to(ROOT)} for packaging")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


_build_module = _load_helper(
    "_kollabor_build_info", ROOT / "kollabor" / "build_info.py"
)
stage_bundled_plugin_assets = _load_helper(
    "_kollabor_bundled_plugin_assets", ROOT / "scripts" / "bundled_plugin_assets.py"
).stage_bundled_plugin_assets

read_embedded_provenance = _build_module.read_embedded_provenance
resolve_build_provenance = _build_module.resolve_build_provenance
write_embedded_provenance = _build_module.write_embedded_provenance


def _capture_build_provenance():
    inherited = read_embedded_provenance(ROOT / _BUILD_INFO)
    return resolve_build_provenance(ROOT, inherited=inherited)


class BuildPyWithProvenance(build_py):
    """Embed provenance and stage bundled web assets for wheel builds."""

    def run(self) -> None:
        super().run()
        write_embedded_provenance(
            Path(self.build_lib) / _BUILD_INFO, _capture_build_provenance()
        )
        self._bundled_plugin_outputs = []
        if (
            "bdist_wheel" in self.distribution.command_obj
            and "editable_wheel" not in self.distribution.command_obj
        ):
            self._bundled_plugin_outputs = stage_bundled_plugin_assets(
                ROOT, Path(self.build_lib)
            )

    def get_outputs(self, include_bytecode: int = 1) -> list[str]:
        outputs = super().get_outputs(include_bytecode)
        known = set(outputs)
        outputs.extend(
            str(path)
            for path in getattr(self, "_bundled_plugin_outputs", [])
            if str(path) not in known
        )
        return outputs


class SdistWithProvenance(sdist):
    """Carry provenance and built-in plugin assets into source archives."""

    def make_release_tree(self, base_dir: str, files: list[str]) -> None:
        super().make_release_tree(base_dir, files)
        write_embedded_provenance(
            Path(base_dir) / _BUILD_INFO, _capture_build_provenance()
        )
        stage_bundled_plugin_assets(ROOT, Path(base_dir))


setup(cmdclass={"build_py": BuildPyWithProvenance, "sdist": SdistWithProvenance})
