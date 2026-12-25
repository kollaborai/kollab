"""Install review jobs publish stylesheet scope findings."""

import asyncio
import io
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

from kollabor_engine import plugin_stage
from kollabor_engine.plugin_jobs import PluginJobs


class _Hub:
    def publish_change(self):
        pass


def test_install_job_exposes_css_warning(monkeypatch):
    manager = PluginJobs(_Hub(), dispatcher=None, controls=None)
    job = {
        "id": "issue-1204",
        "action": "install",
        "status": "staging",
        "updated": time.monotonic(),
        "base": Path("unused-staging-path"),
        "requested_source": "https://example.invalid/plugin",
    }
    manager.jobs[job["id"]] = job
    warning = 'Plugin CSS has selectors outside [data-plugin="hello"]: button'

    async def staged(*_args):
        return ({
            "manifest": {"id": "hello", "name": "Hello"},
            "source": "https://example.invalid/plugin",
            "ref": None,
            "commit": "a" * 40,
            "files_sha256": "b" * 64,
        }, {"css_warning": warning})

    monkeypatch.setattr(manager, "_run_staging", staged)
    asyncio.run(manager._stage(job))

    assert manager.get(job["id"])["css_warning"] == warning


def test_staging_worker_reads_built_stylesheet_and_names_selectors(monkeypatch, tmp_path):
    root = tmp_path / "package"
    stylesheet = root / "web" / "dist" / "index.css"
    stylesheet.parent.mkdir(parents=True)
    stylesheet.write_text(
        "@media (min-width: 1px) { button, [data-plugin=hello] .inside { color: red } }"
    )
    manifest = {"id": "hello", "name": "Hello", "web": {"style": "web/dist/index.css"}}

    def stage_git_source(_source, _stage, _version):
        return {
            "manifest": manifest,
            "source": "https://example.invalid/plugin",
            "ref": None,
            "commit": "a" * 40,
            "files_sha256": "b" * 64,
        }

    monkeypatch.setattr("kollabor_plugins.packages.stage_git_source", stage_git_source)
    request = {"source": "https://example.invalid/plugin", "stage": str(root)}
    stdout = SimpleNamespace(buffer=io.BytesIO())
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=io.BytesIO(json.dumps(request).encode())))
    monkeypatch.setattr(sys, "stdout", stdout)

    assert plugin_stage.main() == 0
    response = json.loads(stdout.buffer.getvalue())
    assert response["preview"]["css_warning"] == (
        'Plugin CSS may affect elements outside [data-plugin="hello"]: button'
    )
