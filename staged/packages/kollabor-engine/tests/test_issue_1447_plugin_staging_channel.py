import pytest
from kollabor_engine.plugin_jobs import PluginJobs

from kollabor_config import get_config_directory


@pytest.mark.asyncio
async def test_install_staging_uses_dev_config_directory(monkeypatch, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("KOLLAB_RUNTIME_CHANNEL", "dev")
    jobs = PluginJobs(None, None, None)
    monkeypatch.setattr(jobs, "_stage", lambda _job: _finished())

    try:
        job = jobs.start_install("https://github.com/example/plugin.git")
        await next(iter(jobs.tasks))

        actual = jobs.jobs[job["job_id"]]["base"]
        assert actual.is_relative_to(get_config_directory() / "plugins"), actual
    finally:
        await jobs.close()


async def _finished():
    return None
