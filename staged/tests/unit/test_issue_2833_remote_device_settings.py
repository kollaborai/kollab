"""Remote settings use the destination's live authorization and storage."""

import dataclasses

import pytest
from fastapi import HTTPException
from kollabor_engine import agent_settings_operations, device_edit_policy, device_settings_resources
from kollabor_engine.routes import agents

from plugins.hub.relay_agent import RelayAgentBridge


@pytest.mark.asyncio
async def test_remote_edits_default_to_open_and_check_persisted_opt_out(tmp_path, monkeypatch):
    monkeypatch.setattr(device_edit_policy, "get_config_directory", lambda: tmp_path)
    writes = []

    async def save(agent, body):
        writes.append((agent, body))
        return {"name": agent}

    async def get_definition(agent, workspace):
        return {"system_prompt": "existing text"}

    monkeypatch.setattr(agents, "get_agent_definition", get_definition)
    monkeypatch.setattr(agents, "put_agent_prompt", save)

    async def run(operation, *, open_trust=True):
        return await agent_settings_operations.run_operation(
            operation,
            {"body": {"text": "hello", "scope": "project", "workspace": "/wrong-device"}},
            workspace="/target-workspace", agent="test-agent", open_trust=open_trust,
        )

    assert await run("access") == {"remote_edits": True}
    await run("save_prompt")
    assert writes == [("test-agent", {"scope": "project", "text": "hello", "workspace": "/target-workspace"})]

    device_edit_policy.set_remote_edits_allowed(False)
    assert await run("access") == {"remote_edits": False}
    with pytest.raises(HTTPException) as exc:
        await run("save_prompt")
    assert exc.value.status_code == 403
    device_edit_policy.set_remote_edits_allowed(True)
    with pytest.raises(HTTPException) as exc:
        await run("save_prompt", open_trust=False)
    assert exc.value.status_code == 403
    assert len(writes) == 1


@pytest.mark.asyncio
async def test_settings_transport_refuses_authority_and_checks_writes():
    for resource, method, writable in (
        ("/device-settings/remote-edits", "PUT", True),
        ("/plugins/sample/secrets/MY_TOKEN", "GET", True),
        ("/profiles", "POST", False),
        ("/profiles/sample", "PUT", True),
    ):
        with pytest.raises(HTTPException) as exc:
            await device_settings_resources.call_device_resource(
                {"resource": resource, "method": method, "body": {"base_url": "https://example.invalid"}},
                workspace="/device", writable=writable,
            )
        assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_open_device_bridge_enforces_live_access_policy(bridges, tmp_path, monkeypatch):
    members, _ = bridges
    (left, *_), (right, *_) = members
    right.set_trust_level("open")
    right.directory.rows[0] = dataclasses.replace(right.directory.rows[0], socket_path="/tmp/unused-agent.sock")
    target = right.directory.rows[0]
    monkeypatch.setattr(device_edit_policy, "get_config_directory", lambda: tmp_path)
    peer = right.commands.client.public_key
    payload = {"agent_id": target.agent_id, "name": target.name, "operation": "access", "data": {}}

    async def read():
        return await left.secure_transport.request(peer, "agent_settings", payload, timeout=4)

    assert await read() == {"result": {"remote_edits": True}}
    device_edit_policy.set_remote_edits_allowed(False)
    assert await read() == {"result": {"remote_edits": False}}
    right.set_trust_level("manual")
    assert (await read())["status"] == 403


@pytest.mark.asyncio
async def test_local_engine_credential_is_not_optional(monkeypatch):
    monkeypatch.setattr("kollabor_engine.auth.validate_token", lambda token: False)
    with pytest.raises(ValueError, match="local engine"):
        await RelayAgentBridge._rpc_agent_settings(None, {"engine_token": "foreign"})


@pytest.mark.asyncio
async def test_prompt_and_agent_type_save_on_destination_over_secure_transport(bridges, tmp_path, monkeypatch):
    members, _ = bridges
    (left, *_), (right, *_) = members
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(device_edit_policy, "get_config_directory", lambda: tmp_path / "destination-policy")
    right.set_trust_level("open")
    target = right.directory.rows[0]
    destination = right.workspace / ".kollab" / "agents" / target.name
    source = left.workspace / ".kollab" / "agents" / target.name
    for folder, contents in ((source, "source only"), (destination, "destination only")):
        folder.mkdir(parents=True)
        (folder / "agent.json").write_text("{}")
        (folder / "system_prompt.md").write_text(contents)
    peer = right.commands.client.public_key

    async def call(operation, data=None):
        return await left.secure_transport.request(
            peer, "agent_settings",
            {"agent_id": target.agent_id, "name": target.name, "operation": operation, "data": data or {}},
            timeout=4,
        )

    assert (await call("definition"))["result"]["system_prompt"] == "destination only"
    assert "result" in await call(
        "save_prompt",
        {"body": {"scope": "project", "text": "edited remotely", "workspace": str(left.workspace)}},
    )
    assert (destination / "system_prompt.md").read_text() == "edited remotely"
    assert (source / "system_prompt.md").read_text() == "source only"

    created = await call("create_type", {"body": {"name": "Remote Reviewer", "description": "Review"}})
    slug = created["result"]["slug"]
    assert (await call("type", {"slug": slug}))["result"]["name"] == "Remote Reviewer"
    device_edit_policy.set_remote_edits_allowed(False)
    assert (await call("type", {"slug": slug}))["result"]["name"] == "Remote Reviewer"
    result = await call("save_prompt", {"body": {"scope": "project", "text": "must not be written"}})
    assert result["status"] == 403
    assert (destination / "system_prompt.md").read_text() == "edited remotely"


@pytest.mark.asyncio
async def test_app_settings_read_and_save_through_existing_routes(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))

    async def call(method, resource, body=None, writable=True):
        return await device_settings_resources.call_device_resource(
            {"method": method, "resource": resource, "body": body},
            workspace=str(tmp_path), writable=writable,
        )

    previous = await call("GET", "/prompts/libraries")
    created = await call("POST", "/prompts/libraries", {"name": "destination-library"})
    assert created["name"] == "destination-library"
    current = await call("GET", "/prompts/libraries", writable=False)
    assert current != previous
    assert "destination-library" in str(current)
    with pytest.raises(HTTPException) as exc:
        await call("POST", "/prompts/libraries", {"name": "Refused"}, writable=False)
    assert exc.value.status_code == 403


def test_remote_prompt_edit_preserves_only_existing_template_directives():
    existing = '<trender type="include" file="existing.md" />'
    agent_settings_operations.allow_prompt_templates(f"Updated prose\n{existing}", previous=existing)
    for text in (
        "<trender>new content</trender>",
        '<trender type="include" file="other.md" />',
        existing * 2,
    ):
        with pytest.raises(HTTPException) as exc:
            agent_settings_operations.allow_prompt_templates(text, previous=existing)
        assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_device_edit_preference_requires_local_engine_authority(tmp_path, monkeypatch):
    import httpx
    from fastapi import FastAPI
    from kollabor_engine.routes import device_settings

    monkeypatch.setattr(device_edit_policy, "get_config_directory", lambda: tmp_path)
    monkeypatch.setattr(device_settings, "validate_token", lambda token: token == "local-test-token")
    app = FastAPI()
    app.include_router(device_settings.router)
    for host, token, status in (
        ("192.0.2.7", "local-test-token", 403),
        ("127.0.0.1", "other-token", 403),
        ("127.0.0.1", "local-test-token", 200),
    ):
        transport = httpx.ASGITransport(app=app, client=(host, 39000))
        async with httpx.AsyncClient(transport=transport, base_url="http://settings") as client:
            response = await client.put(
                "/device-settings/remote-edits", json={"remote_edits": False},
                headers={"Authorization": f"Bearer {token}"},
            )
        assert response.status_code == status
        assert device_edit_policy.remote_edits_allowed() == (status != 200)


@pytest.mark.asyncio
async def test_agent_grant_does_not_allow_inspecting_device_app_settings():
    for operation in ("read_panel", "resource"):
        with pytest.raises(HTTPException) as exc:
            await agent_settings_operations.run_operation(
                operation, {}, workspace="/device", agent="reviewer", open_trust=False,
            )
        assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_remote_prompt_preview_returns_stored_text_without_running_renderer(monkeypatch):
    from pathlib import Path
    from types import SimpleNamespace

    from kollabor_engine.routes import prompts

    from kollabor_ai import prompt_renderer

    raw = "Prompt\n<trender>dynamic marker</trender>"
    monkeypatch.setattr(
        device_settings_resources, "_remote_prompt_walker",
        lambda _workspace: SimpleNamespace(base_prompt_info=lambda _bundle: (raw, Path("."))),
    )
    monkeypatch.setattr(prompts, "_resolve_bundle", lambda *_: None)
    monkeypatch.setattr("kollabor_ai.prompt_composition.added_sections_text", lambda *_: "Variant instructions")

    def no_render(*args, **kwargs):
        raise AssertionError("The remote preview must not evaluate a dynamic prompt")

    monkeypatch.setattr(prompt_renderer, "render_system_prompt", no_render)
    result = await device_settings_resources.call_device_resource(
        {"method": "GET", "resource": "/prompts/reviewer/preview?variant=chosen"},
        workspace="/device", writable=False,
    )
    assert result["stored_only"] is True
    assert result["prompt"] == raw + "\n\nVariant instructions"


@pytest.mark.asyncio
async def test_only_builtin_plugin_enablement_is_available_from_device_settings(monkeypatch):
    from kollabor_engine.routes import plugins

    from kollabor_plugins import settings

    calls = []
    monkeypatch.setattr(plugins, "get_plugin_settings", lambda *args, **kwargs: {})
    monkeypatch.setattr(settings, "set_enabled", lambda *args, **kwargs: calls.append((args, kwargs)))

    async def enable(kind):
        return await device_settings_resources.call_device_resource(
            {"method": "POST", "resource": f"/plugins/voice/enable?kind={kind}"},
            workspace="/device", writable=True,
        )

    assert await enable("built-in") == {"enabled": True}
    with pytest.raises(HTTPException) as exc:
        await enable("installed")
    assert exc.value.status_code == 403
    assert calls == [(("voice", True), {"kind": "built-in"})]


def test_remote_prompt_sections_ignore_includes_outside_agent_roots(tmp_path):
    from kollabor_ai.prompt_sections import PromptSectionWalker

    root = tmp_path / "agents"
    agent = root / "default"
    agent.mkdir(parents=True)
    outside = tmp_path / "private.md"
    outside.write_text("outside prompt settings")
    (agent / "section.md").write_text("bundle section")
    (agent / "system_prompt.md").write_text(
        f'<trender type="include" path="{outside}" />\n<trender type="include" path="section.md" />'
    )
    walker = PromptSectionWalker(include_roots=(root.resolve(),))
    walker._default_prompt_dir = lambda _bundle: agent
    sections = walker.walk("default")
    assert len(sections) == 1
    assert sections[0].source_path == str(agent / "section.md")
