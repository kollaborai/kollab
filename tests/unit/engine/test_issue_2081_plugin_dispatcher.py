"""Regression coverage for plugin dispatcher retirement races."""

import asyncio
from types import SimpleNamespace

import pytest
from fastapi import APIRouter, FastAPI, HTTPException


class _Lifecycle:
    async def __aexit__(self, *_args):
        return None


class _Tokens:
    def mint(self, _context):
        return "token"


def _loaded_plugin(dispatcher_module, revision="old", name="old"):
    return dispatcher_module._LoadedPlugin(
        FastAPI(), _Lifecycle(), revision, f"_{name}", object()
    )


def _registry(monkeypatch):
    # `services` copies the name when it is imported. Import it before the change, or it keeps the fake for good.
    from kollabor_plugins import packages, services

    def fake(_path):
        return {"plugins": {"hello": {"files_sha256": "new"}}, "dev": {}}

    monkeypatch.setattr(packages, "_read_registry", fake)
    monkeypatch.setattr(services, "_read_registry", fake)


@pytest.mark.asyncio
async def test_retirement_waiters_share_one_loaded_revision(tmp_path, monkeypatch):
    from kollabor_engine.routes import plugins

    _registry(monkeypatch)
    context = SimpleNamespace(
        root=tmp_path, manifest={"engine": "engine.py:make_router"}, token=None
    )
    checked = 0
    all_waiting = asyncio.Event()

    def context_for_plugin(_plugin_id, _hub):
        nonlocal checked
        checked += 1
        if checked == 3:
            all_waiting.set()
        return context

    monkeypatch.setattr(plugins, "_engine_context", context_for_plugin)
    released_vendors = []
    monkeypatch.setattr(plugins, "_release_vendor", released_vendors.append)
    dispatcher = plugins.PluginDispatcher(plugins.PluginEventHub(), _Tokens())
    retired = _loaded_plugin(plugins)
    retired.active = 1
    dispatcher._retired["hello"] = [retired]
    load_count = 0

    async def load(_context, revision, _entrypoint):
        nonlocal load_count
        load_count += 1
        return _loaded_plugin(plugins, revision, f"loaded-{load_count}")

    monkeypatch.setattr(dispatcher, "_load", load)
    waiters = [asyncio.create_task(dispatcher._acquire("hello")) for _ in range(3)]
    await all_waiting.wait()
    await dispatcher._release("hello", retired)
    loaded = await asyncio.gather(*waiters)
    for item in loaded:
        await dispatcher._release("hello", item)
    await dispatcher.shutdown()

    assert load_count == 1
    assert len(released_vendors) == 2


@pytest.mark.parametrize("unavailable_status", [403, 404])
@pytest.mark.asyncio
async def test_retirement_waiter_revalidates_unavailable_plugin(
    tmp_path, monkeypatch, unavailable_status
):
    from kollabor_engine.routes import plugins

    _registry(monkeypatch)
    enabled = True
    checked = asyncio.Event()

    def context_for_plugin(_plugin_id, _hub):
        nonlocal enabled
        if not enabled:
            raise HTTPException(status_code=unavailable_status, detail="Plugin unavailable")
        checked.set()
        return SimpleNamespace(
            root=tmp_path, manifest={"engine": "engine.py:make_router"}, token=None
        )

    monkeypatch.setattr(plugins, "_engine_context", context_for_plugin)
    monkeypatch.setattr(plugins, "_release_vendor", lambda _vendor: None)
    dispatcher = plugins.PluginDispatcher(plugins.PluginEventHub(), _Tokens())
    retired = _loaded_plugin(plugins)
    retired.active = 1
    dispatcher._retired["hello"] = [retired]
    load_count = 0

    async def load(*_args):
        nonlocal load_count
        load_count += 1
        return _loaded_plugin(plugins, "new", "unexpected")

    monkeypatch.setattr(dispatcher, "_load", load)
    waiter = asyncio.create_task(dispatcher._acquire("hello"))
    await checked.wait()
    enabled = False
    await dispatcher._release("hello", retired)

    with pytest.raises(HTTPException) as error:
        await waiter
    assert error.value.status_code == 404
    assert load_count == 0


@pytest.mark.asyncio
async def test_padded_remote_header_activates_local_guard(monkeypatch):
    from kollabor_engine.routes import plugins

    dispatcher = plugins.PluginDispatcher(plugins.PluginEventHub(), _Tokens())
    router = APIRouter()

    @router.get("/api/private")
    @plugins._local_guard
    async def private_route():
        return {"secret": True}

    subapp = FastAPI()
    subapp.include_router(router)
    loaded = plugins._LoadedPlugin(subapp, _Lifecycle(), "revision", "_private", object())

    async def acquire(_plugin_id):
        return loaded

    async def release(_plugin_id, _loaded):
        return None

    monkeypatch.setattr(dispatcher, "_acquire", acquire)
    monkeypatch.setattr(dispatcher, "_release", release)
    sent = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    await dispatcher(
        {
            "type": "http",
            "method": "GET",
            "path": "/api/private",
            "raw_path": b"/api/private",
            "query_string": b"",
            "headers": [(b"x-kollab-plugin-remote", b" 1 ")],
            "path_params": {"plugin_id": "hello"},
            "root_path": "",
            "scheme": "http",
            "server": ("test", 80),
            "client": ("test", 1234),
            "http_version": "1.1",
        },
        receive,
        send,
    )

    assert sent[0]["status"] == 403
