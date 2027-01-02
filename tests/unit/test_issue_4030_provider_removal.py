import json

import kollabor_ai.profile_manager as profile_module
from kollabor_ai.profile_manager import ProfileManager


def setup_manager(monkeypatch, tmp_path):
    global_path = tmp_path / 'global.json'
    local_path = tmp_path / 'local.json'
    for path, name in ((global_path, 'cloud'), (local_path, 'folder')):
        path.write_text(json.dumps({'kollabor': {'llm': {'profiles': {
            name: {'provider': 'anthropic', 'model': 'example'}
        }}}}), encoding='utf-8')
    monkeypatch.setattr(profile_module, 'get_existing_global_config_path', lambda: global_path)
    monkeypatch.setattr(profile_module, 'get_local_config_path_candidates', lambda folder=None: [local_path])
    monkeypatch.setattr(ProfileManager, '_detect_oauth_provider', lambda self: None)
    return ProfileManager(), global_path, local_path


def profiles(path):
    return json.loads(path.read_text(encoding='utf-8'))['kollabor']['llm']['profiles']


def test_removal_from_both_scopes(monkeypatch, tmp_path):
    manager, global_path, local_path = setup_manager(monkeypatch, tmp_path)
    assert manager.remove_provider_profiles('anthropic') == ['cloud', 'folder']
    assert not profiles(global_path)
    assert not profiles(local_path)


def test_global_failure_retains_folder_removal(monkeypatch, tmp_path):
    manager, global_path, local_path = setup_manager(monkeypatch, tmp_path)
    original = profile_module.write_text_atomic

    def deny_global(path, data, *args, **kwargs):
        if path == global_path:
            raise PermissionError('denied')
        return original(path, data, *args, **kwargs)

    monkeypatch.setattr(profile_module, 'write_text_atomic', deny_global)
    result = manager.remove_provider_profiles('anthropic')
    assert result == ['folder']
    assert manager.provider_removal_failed_scopes == ['for all projects']
    assert 'cloud' in profiles(global_path)
    assert not profiles(local_path)
    monkeypatch.setattr(profile_module, 'write_text_atomic', original)
    assert manager.remove_provider_profiles('anthropic') == ['cloud']
    assert manager.provider_removal_failed_scopes == []
    assert manager.remove_provider_profiles('anthropic') == []


def test_panel_reports_remaining_scope(monkeypatch):
    import asyncio

    from tests.unit.test_llm_provider_removal import _setup

    panel, ctx, _, manager = _setup(monkeypatch)
    manager.provider_removal_failed_scopes = ['for all projects']
    manager.remove_provider_profiles = lambda provider: ['anthropic-local']
    result = asyncio.run(panel.act(ctx, 'remove_provider', {'name': 'anthropic-cloud-model'}))
    assert not result['ok']
    assert 'for all projects' in result['message']
    assert result['panel'] is not None


def test_picker_reports_remaining_scope():
    import asyncio

    from tests.unit.test_loadout_provider_removal import _view

    view, _, manager = _view()
    manager.provider_removal_failed_scopes = ['for all projects']
    manager.remove_provider_profiles = lambda provider: ['anthropic-local']
    asyncio.run(view._confirm_remove_provider(view._items[view._selected]))
    assert 'for all projects' in view._note


def test_unreadable_global_does_not_block_folder(monkeypatch, tmp_path):
    manager, global_path, local_path = setup_manager(monkeypatch, tmp_path)
    global_path.write_text('{', encoding='utf-8')
    assert manager.remove_provider_profiles('anthropic') == ['folder']
    assert manager.provider_removal_failed_scopes == ['for all projects']
    assert not profiles(local_path)
    assert global_path.read_text(encoding='utf-8') == '{'
