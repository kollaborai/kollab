"""MCP identities stay scoped to a server across discovery and execution."""

import json
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor_agent import mcp_integration
from kollabor_agent.mcp_identity import resolve_mcp_name
from kollabor_agent.tool_executor import ToolExecutor
from kollabor_events.models import EventType


def test_raw_tool_name_that_matches_another_wire_alias_is_ambiguous():
    registry = {
        'mcp_alias': {'server': 'first', 'remote_name': 'probe'},
        'mcp_other': {'server': 'second', 'remote_name': 'mcp_alias'},
    }
    assert resolve_mcp_name(registry, 'mcp_alias') == (None, True)
    assert resolve_mcp_name(registry, 'mcp:first:probe') == ('mcp_alias', False)
    assert resolve_mcp_name(registry, 'mcp:second:mcp_alias') == ('mcp_other', False)
    executor = ToolExecutor(mcp_integration=None, event_bus=None, terminal_timeout=30, mcp_timeout=30)
    assert '\x1b' not in executor._get_display_name({'type': 'mcp_tool', 'name': 'bad\x1bname'})


def test_scoped_tool_exposure_indexes_the_registry_once(monkeypatch, tmp_path):
    class CountingRegistry(dict):
        scans = 0

        def items(self):
            self.scans += 1
            return super().items()

    monkeypatch.setattr(mcp_integration.MCPIntegration, '_load_mcp_config', lambda self: None)
    integration = mcp_integration.MCPIntegration(workspace=tmp_path)
    integration._get_registry_tools = lambda: []
    integration.tool_registry = CountingRegistry({
        f'alias_{index}': {
            'server': 'fixture', 'remote_name': f'tool_{index}', 'enabled': True,
            'definition': {'name': f'alias_{index}', 'parameters': {'type': 'object'}},
        }
        for index in range(3000)
    })
    integration.set_run_tool_scope(['mcp:fixture:tool_0'])
    assert [item['name'] for item in integration.get_tool_definitions_for_api()] == ['alias_0']
    assert integration.tool_registry.scans == 2


@pytest.mark.asyncio
async def test_unsafe_server_names_are_not_logged_or_connected(monkeypatch, tmp_path, caplog):
    monkeypatch.setattr(mcp_integration.MCPIntegration, '_load_mcp_config', lambda self: None)
    integration = mcp_integration.MCPIntegration(workspace=tmp_path)
    name = 'server\x1b[31mfixture-private-name'
    (tmp_path / 'mcp_settings.json').write_text(json.dumps({'servers': {name: {'type': 'stdio', 'command': 'echo'}}}))
    integration._load_config_from_dir(tmp_path, 'fixture')
    assert name not in integration.mcp_servers
    assert 'fixture-private-name' not in caplog.text
    with pytest.raises(ValueError, match='Invalid MCP server name'):
        await integration._connect_and_list_tools(name, 'echo')


def test_bad_definition_does_not_hide_valid_servers(monkeypatch, tmp_path):
    monkeypatch.setattr(mcp_integration.MCPIntegration, '_load_mcp_config', lambda self: None)
    integration = mcp_integration.MCPIntegration(workspace=tmp_path)
    config = {'servers': {'broken': None, 'working': {'type': 'stdio', 'command': sys.executable}}}
    path = tmp_path / 'mcp_settings.json'
    path.write_text(json.dumps(config))
    integration._load_config_from_dir(tmp_path, 'fixture')
    assert list(integration.mcp_servers) == ['working']
    assert json.loads(path.read_text()) == config


@pytest.mark.asyncio
async def test_manual_registration_uses_server_scoped_names(monkeypatch, tmp_path):
    monkeypatch.setattr(mcp_integration.MCPIntegration, '_load_mcp_config', lambda self: None)
    integration = mcp_integration.MCPIntegration(workspace=tmp_path)
    assert await integration.register_mcp_tool('probe', 'first', {'name': 'probe'})
    assert await integration.register_mcp_tool('probe', 'second', {'name': 'probe'})
    assert len(integration.tool_registry) == 2
    assert resolve_mcp_name(integration.tool_registry, 'probe') == (None, True)
    for server in ('first', 'second'):
        alias, ambiguous = resolve_mcp_name(integration.tool_registry, f'mcp:{server}:probe')
        assert not ambiguous and integration.tool_registry[alias]['definition']['name'] == alias
    assert not await integration.register_mcp_tool('bad\x1bname', 'first')


@pytest.mark.asyncio
async def test_duplicate_server_tools_keep_distinct_identity_and_scopes(monkeypatch, tmp_path, caplog):
    class Connection:
        def __init__(self, name, _command, **_kwargs):
            self.name, self.initialized = name, False
            self._pending_requests = set()

        async def connect(self):
            self.initialized = True
            return True

        async def initialize(self):
            return True

        async def list_tools(self):
            return [
                {'name': 'probe', 'inputSchema': {'type': 'object'}},
                {'name': 'bad\x1b[31mfixture-private-name', 'inputSchema': {'type': 'object'}},
            ]

        async def call_tool(self, name, _arguments, timeout=None):
            return {'content': [{'type': 'text', 'text': f'{self.name}:{name}'}]}

        async def close(self):
            self.initialized = False

    monkeypatch.setattr(mcp_integration.MCPIntegration, '_load_mcp_config', lambda self: None)
    monkeypatch.setattr(mcp_integration, 'MCPServerConnection', Connection)
    bus = SimpleNamespace(emit_with_hooks=AsyncMock(return_value={}), get_service=lambda _name: None)
    integration = mcp_integration.MCPIntegration(workspace=tmp_path, event_bus=bus)
    integration._get_registry_tools = lambda: []
    integration.mcp_servers = {
        'first': {'type': 'stdio', 'command': 'first-fixture'},
        'second': {'type': 'stdio', 'command': 'second-fixture'},
    }
    try:
        await integration.connect_mcp_server('first')
        await integration.connect_mcp_server('second')
        registry = integration.tool_registry
        assert len(registry) == 2
        assert 'fixture-private-name' not in caplog.text
        ids = {item['server']: alias for alias, item in registry.items()}
        assert ids['first'] != ids['second']
        assert registry[ids['first']]['canonical_name'] == 'mcp:first:probe'
        assert (await integration.call_mcp_tool(ids['first'], {}))['content'][0]['text'] == 'first:probe'
        assert (await integration.call_mcp_tool('mcp:second:probe', {}))['content'][0]['text'] == 'second:probe'
        for event in (EventType.MCP_TOOL_CALL_PRE, EventType.MCP_TOOL_CALL_POST):
            payloads = [call.args[1] for call in bus.emit_with_hooks.await_args_list if call.args[0] == event]
            assert [payload['canonical_name'] for payload in payloads] == ['mcp:first:probe', 'mcp:second:probe']
            assert all(payload['mcp_tool_name'] == 'probe' for payload in payloads)
        assert 'ambiguous' in (await integration.call_mcp_tool('probe', {}))['error'].lower()

        integration.set_run_tool_scope(['mcp:first:probe'])
        assert [item['name'] for item in integration.get_tool_definitions_for_api()] == [ids['first']]
        integration.set_run_tool_scope(['probe'])
        assert integration.get_tool_definitions_for_api() == []

        executor = ToolExecutor(mcp_integration=integration, event_bus=None, terminal_timeout=30, mcp_timeout=30)
        executor.set_bundle_scope(['mcp:first:probe'])
        assert executor._check_bundle_scope('mcp_tool', tool_name=ids['first']) is None
        assert executor._check_bundle_scope('mcp_tool', tool_name=ids['second']) is not None
        found = await executor._execute_tool_search({'type': 'tool_search', 'id': 'find', 'query': 'probe'})
        assert 'mcp:first:probe' in found.output and 'mcp:second:probe' in found.output
        loaded = await executor._execute_tool_load({'type': 'tool_load', 'id': 'load', 'name': 'mcp:first:probe'})
        assert loaded.success and loaded.metadata['mcp_tool_name'] == 'probe'
        assert loaded.metadata['mcp_wire_name'] == ids['first']
        assert ids['first'] in loaded.output
        denied = await executor._execute_tool_load({'type': 'tool_load', 'id': 'deny', 'name': 'mcp:second:probe'})
        assert not denied.success
        executor.set_bundle_scope(['probe'])
        ambiguous = await executor._execute_tool_load(
            {'type': 'tool_load', 'id': 'ambiguous', 'name': 'mcp:first:probe'}
        )
        assert not ambiguous.success

        from kollabor_agent.permissions.manager import PermissionManager
        from kollabor_tui import display_tap

        semantic = []
        monkeypatch.setattr(
            display_tap, 'publish_semantic', lambda _bus, kind, **fields: semantic.append((kind, fields))
        )
        executor.event_bus = bus
        executor.set_bundle_scope(['mcp:first:probe'])
        result = await executor.execute_tool({
            'type': 'mcp_tool', 'id': 'call-first', 'name': ids['first'], 'arguments': {},
            'server_name': 'second', 'mcp_tool_name': 'forged', 'mcp_canonical_name': 'forged',
        })
        assert result.success
        pre = [call.args[1]['tool_data'] for call in bus.emit_with_hooks.await_args_list
               if call.args[0] == EventType.TOOL_CALL_PRE][-1]
        assert pre['name'] == ids['first'] and pre['server_name'] == 'first'
        assert pre['mcp_tool_name'] == 'probe' and pre['mcp_canonical_name'] == 'mcp:first:probe'
        risk = SimpleNamespace(level=SimpleNamespace(name='LOW'), reason='', matched_pattern=None)
        details = PermissionManager.__new__(PermissionManager)._build_confirmation_details(pre, risk)
        assert details['server_name'] == 'first' and details['mcp_tool_name'] == 'probe'
        assert [fields['tool_name'] for kind, fields in semantic if kind in ('tool_start', 'tool_result')] == [
            'mcp:first:probe', 'mcp:first:probe'
        ]
        prior_hooks = bus.emit_with_hooks.await_count
        executor.set_bundle_scope(['mcp'])
        denied_call = await executor.execute_tool({'type': 'mcp_tool', 'id': 'ambiguous-call', 'name': 'probe'})
        assert not denied_call.success and 'ambiguous' in denied_call.error.lower()
        assert bus.emit_with_hooks.await_count == prior_hooks

        await integration.disconnect_mcp_server('second')
        assert (await integration.call_mcp_tool('probe', {}))['content'][0]['text'] == 'first:probe'
        assert [item['name'] for item in integration.get_tool_definitions_for_api()] == [ids['first']]
    finally:
        await integration.shutdown()
