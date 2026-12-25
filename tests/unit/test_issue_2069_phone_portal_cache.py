import gzip
import hashlib

import pytest
from aiohttp.test_utils import make_mocked_request

from plugins.hub import phone_portal


def request(asset, *, query="", headers=None):
    return make_mocked_request(
        "GET",
        f"/relay/v1/phone/{asset}{query}",
        headers=headers or {},
        match_info={"asset": asset},
    )


@pytest.mark.asyncio
async def test_phone_portal_compression_cache_and_headers(tmp_path, monkeypatch):
    content = b"PhoneLink loader contents;" * 18000
    (tmp_path / "loader.js").write_bytes(content)
    (tmp_path / "index.html").write_text("PhoneLink")
    monkeypatch.setattr(phone_portal, "static_directory", lambda: tmp_path)
    digest = hashlib.sha256(content).hexdigest()

    response = await phone_portal.phone_page(
        request(
            "loader.js",
            query=f"?rev={digest[:16]}",
            headers={"Accept-Encoding": "gzip"},
        )
    )
    assert response.headers["Content-Encoding"] == "gzip"
    assert "Accept-Encoding" in response.headers["Vary"]
    assert len(response.body) < 200 * 1024
    assert gzip.decompress(response.body) == content
    assert response.headers["Cache-Control"] == "public, max-age=31536000, immutable"
    assert "object-src 'none'" in response.headers["Content-Security-Policy"]
    assert response.headers["Cross-Origin-Opener-Policy"] == "same-origin"
    assert response.headers["Cross-Origin-Resource-Policy"] == "same-origin"
    assert response.headers["Permissions-Policy"]
    etag = response.headers["ETag"]
    conditional = await phone_portal.phone_page(
        request("loader.js", headers={"If-None-Match": etag})
    )
    assert conditional.status == 304
    assert conditional.headers["ETag"] == etag
    assert "Accept-Encoding" in conditional.headers["Vary"]
    stale = await phone_portal.phone_page(
        request(
            "loader.js", query="?rev=wrong", headers={"Accept-Encoding": "gzip;q=0"}
        )
    )
    assert "immutable" not in stale.headers["Cache-Control"]
    assert "Content-Encoding" not in stale.headers
    assert stale.body == content
    index = await phone_portal.phone_page(request("", query=f"?rev={digest[:16]}"))
    assert index.headers["Cache-Control"] == "no-store"


@pytest.mark.asyncio
async def test_brotli_negotiation_and_asset_change(tmp_path, monkeypatch):
    content = b"Hello PhoneLink"
    loader = tmp_path / "loader.js"
    loader.write_bytes(content)
    compressed = bytes.fromhex("0b078048656c6c6f2050686f6e654c696e6b03")
    (tmp_path / "loader.js.br").write_bytes(compressed)
    (tmp_path / "loader.js.br.sha256").write_text(hashlib.sha256(content).hexdigest())
    monkeypatch.setattr(phone_portal, "static_directory", lambda: tmp_path)
    response = await phone_portal.phone_page(
        request("loader.js", headers={"Accept-Encoding": "gzip;q=0.5, br"})
    )
    assert response.headers["Content-Encoding"] == "br"
    assert response.body == compressed
    previous = response.headers["ETag"]
    gzip_response = await phone_portal.phone_page(
        request("loader.js", headers={"Accept-Encoding": "br;q=0, gzip"})
    )
    assert gzip_response.headers["Content-Encoding"] == "gzip"
    assert gzip.decompress(gzip_response.body) == content
    loader.write_bytes(b"Changed PhoneLink loader")
    changed = await phone_portal.phone_page(
        request("loader.js", headers={"If-None-Match": previous})
    )
    assert changed.status == 200
    assert changed.headers["ETag"] != previous
    assert changed.body == b"Changed PhoneLink loader"
