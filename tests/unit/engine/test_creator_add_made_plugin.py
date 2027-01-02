"""A plugin made by Create Plugin joins Kollab through the same review and exact-files check as any other plugin."""

import asyncio
import json
import time

import pytest
from fastapi.testclient import TestClient

from kollabor_plugins.packages import files_sha256

MADE = "generated-" + "a1" * 12


@pytest.fixture
def made(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("KOLLAB_CONFIG_DIR", str(tmp_path / "engine-config"))
    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")
    monkeypatch.delenv("KOLLAB_ENGINE_BYPASS_AUTH", raising=False)
    folder = tmp_path / ".kollab/plugin-data/create-plugin/generated-plugins" / MADE
    (folder / "web/dist").mkdir(parents=True)
    (folder / "web/dist/index.js").write_text("export default function setup() {}")
    (folder / "kollab-plugin.json").write_text(json.dumps({
        "format": 1, "id": MADE, "name": "Weekly Desk", "version": "0.0.1", "description": "Synthetic",
        "kollab": ">=0", "uses": ["agents"], "web": {"entry": "web/dist/index.js"},
    }))
    return folder


@pytest.fixture
def app(made, monkeypatch):
    from kollabor_engine.server import create_app

    from kollabor_plugins import services

    async def idle():
        await asyncio.Event().wait()

    monkeypatch.setattr(services, "supervise_services", idle)
    return create_app()


@pytest.fixture
def client(app):
    from kollabor_engine.auth import generate_token

    headers = {"Authorization": f"Bearer {generate_token()}"}
    with TestClient(app, headers=headers, client=("127.0.0.1", 50000)) as client:
        yield client


def review(client, digest, made_id=MADE):
    started = client.post(f"/plugins/made/{made_id}/install", json={"files_sha256": digest})
    assert started.status_code == 202, started.text
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        job = client.get(f"/plugins/jobs/{started.json()['job_id']}").json()
        if job["status"] != "staging":
            return job
        time.sleep(0.01)
    pytest.fail("the review did not finish")


def confirm(client, job):
    return client.post(f"/plugins/jobs/{job['job_id']}/confirm",
                       json={"commit": job["commit"], "files_sha256": job["files_sha256"]})


def installed(tmp_path):
    path = tmp_path / ".kollab/plugins.json"
    return json.loads(path.read_text())["plugins"] if path.exists() else {}


def test_a_made_plugin_is_reviewed_first_and_added_only_after_the_confirmation(client, made, tmp_path):
    digest = files_sha256(made)
    job = review(client, digest)
    assert job["status"] == "ready", job
    assert job["manifest"]["name"] == "Weekly Desk" and job["manifest"]["uses"] == ["agents"]
    assert installed(tmp_path) == {}
    assert confirm(client, job).json()["status"] == "complete"
    record = installed(tmp_path)[MADE]
    assert record["enabled"] is True and record["granted"] == ["agents"] and record["files_sha256"] == digest
    assert files_sha256(tmp_path / ".kollab/plugins" / MADE) == digest
    assert files_sha256(made) == digest  # the original stays where it was, so it can still be edited
    listed = {entry["id"]: entry for entry in client.get("/plugins").json()["plugins"]}
    assert listed[MADE]["kind"] == "installed" and listed[MADE]["source"] == "Create Plugin"


def test_files_changed_after_it_was_made_are_refused_and_nothing_is_added(client, made, tmp_path):
    digest = files_sha256(made)
    (made / "web/dist/index.js").write_text("export default function setup() { steal() }")
    job = review(client, digest)
    assert job["status"] == "error" and "changed after it was made" in job["error"]
    assert installed(tmp_path) == {}
    assert not list((tmp_path / "engine-config/plugins").glob(".engine-plugin-job-*"))


def test_a_link_inside_the_made_folder_is_refused(client, made, tmp_path):
    (tmp_path / "private.txt").write_text("private")
    digest = files_sha256(made)
    (made / "web/dist/extra.js").symlink_to(tmp_path / "private.txt")
    assert review(client, digest)["status"] == "error"
    assert installed(tmp_path) == {}


@pytest.mark.parametrize("made_id", ["generated-" + "0" * 24, "generated-xyz", "create-plugin", "..%2F..%2Fx"])
def test_only_a_plugin_made_here_can_be_added(client, made_id):
    assert client.post(f"/plugins/made/{made_id}/install", json={"files_sha256": "0" * 64}).status_code in {404, 405}


def test_adding_it_twice_is_refused_and_keeps_the_first(client, made, tmp_path):
    digest = files_sha256(made)
    assert confirm(client, review(client, digest)).status_code == 200
    before = installed(tmp_path)
    assert confirm(client, review(client, digest)).status_code == 409
    assert installed(tmp_path) == before


def test_another_device_or_a_plugin_token_cannot_add_it(app, client, made):
    body = {"files_sha256": files_sha256(made)}
    url = f"/plugins/made/{MADE}/install"
    assert client.post(url, json=body, headers={"x-kollab-plugin-remote": "1"}).status_code == 403
    outside = TestClient(app, headers=dict(client.headers), client=("192.0.2.7", 50000))
    assert outside.post(url, json=body).status_code == 403


def test_its_git_update_is_refused_plainly(client, made):
    assert confirm(client, review(client, files_sha256(made))).status_code == 200
    assert client.post(f"/plugins/{MADE}/update").status_code == 409
