import os

import pytest
from aiohttp.test_utils import make_mocked_request

from plugins.hub import phone_portal


@pytest.mark.asyncio
async def test_brotli_sidecar_is_not_reused_after_same_metadata_asset_change(
    tmp_path, monkeypatch
):
    asset = tmp_path / "loader.js"
    asset.write_bytes(b"old-loader")
    sidecar = tmp_path / "loader.js.br"
    sidecar.write_bytes(b"old-brotli-bytes")
    monkeypatch.setattr(phone_portal, "static_directory", lambda: tmp_path)
    original_stat = asset.stat()

    asset.write_bytes(b"new-loader")
    os.utime(asset, ns=(original_stat.st_atime_ns, original_stat.st_mtime_ns))
    response = await phone_portal.phone_page(
        make_mocked_request(
            "GET", "/", headers={"Accept-Encoding": "br"}, match_info={"asset": "loader.js"}
        )
    )

    assert response.body == b"new-loader"
    assert "Content-Encoding" not in response.headers
