import os

import pytest
from aiohttp.test_utils import make_mocked_request

from plugins.hub import phone_portal


@pytest.mark.asyncio
async def test_changed_asset_with_preserved_metadata_is_served_fresh(tmp_path, monkeypatch):
    asset = tmp_path / "loader.js"
    asset.write_bytes(b"old-loader")
    monkeypatch.setattr(phone_portal, "static_directory", lambda: tmp_path)

    first = await phone_portal.phone_page(
        make_mocked_request("GET", "/", match_info={"asset": "loader.js"})
    )
    original_etag = first.headers["ETag"]
    original_stat = asset.stat()
    asset.write_bytes(b"new-loader")
    os.utime(asset, ns=(original_stat.st_atime_ns, original_stat.st_mtime_ns))

    second = await phone_portal.phone_page(
        make_mocked_request("GET", "/", match_info={"asset": "loader.js"})
    )
    assert second.body == b"new-loader"
    assert second.headers["ETag"] != original_etag

    revalidated = await phone_portal.phone_page(
        make_mocked_request(
            "GET",
            "/",
            headers={"If-None-Match": original_etag},
            match_info={"asset": "loader.js"},
        )
    )
    assert revalidated.status == 200
    assert revalidated.body == b"new-loader"
