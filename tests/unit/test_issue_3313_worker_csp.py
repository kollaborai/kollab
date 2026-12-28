"""The web UI permits Monaco's blob workers without loosening scripts."""

import base64
import hashlib

import pytest
from fastapi.testclient import TestClient
from kollabor_webui import server


@pytest.mark.parametrize("with_import_map", [False, True])
def test_worker_policy_on_page_and_assets(monkeypatch, tmp_path, with_import_map):
    content = '{"imports":{}}'
    index = f'<script type="importmap">{content}</script>' if with_import_map else '<html></html>'
    dist = tmp_path / 'dist'
    (dist / 'assets').mkdir(parents=True)
    (dist / 'index.html').write_text(index)
    (dist / 'assets' / 'app.js').write_text('export {}')
    monkeypatch.delenv('KOLLAB_FRONTEND_DIST', raising=False)
    monkeypatch.setattr(server, 'SOURCE_ASSISTANT_STATIC_DIR', dist)
    monkeypatch.setattr(server, 'ASSISTANT_STATIC_DIR', tmp_path / 'absent')
    script = "script-src 'self'"
    if with_import_map:
        digest = base64.b64encode(hashlib.sha256(content.encode()).digest()).decode()
        script += f" 'sha256-{digest}'"
    with TestClient(server.create_app(), base_url='http://127.0.0.1', client=('127.0.0.1', 12345)) as client:
        for path in ('/', '/other-route'):
            assert client.get(path).headers['content-security-policy'] == f"{script}; worker-src 'self' blob:"
        policy = client.get('/assets/app.js').headers['content-security-policy']
        assert policy == "script-src 'self'; worker-src 'self' blob:"
