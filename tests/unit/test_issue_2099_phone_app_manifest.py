import json

from kollabor_engine import phone_link


def test_signed_phone_app_manifest_includes_camel_case_chunks(tmp_path, monkeypatch):
    (tmp_path / "phone-app.js.gz").write_bytes(b"entry")
    (tmp_path / "CodeEditorView-A1b2.js").write_bytes(b"chunk")
    (tmp_path / "_virtual_kollab-changelog-A1b2.js").write_bytes(b"virtual")
    monkeypatch.setattr(phone_link, "_app_serial", lambda: 100)

    body = phone_link.signed_app_manifest(tmp_path, "a" * 64, lambda _message: "signature")

    assert [row["name"] for row in json.loads(body)["files"]] == [
        "_virtual_kollab-changelog-A1b2.js",
        "CodeEditorView-A1b2.js",
        "phone-app.js.gz",
    ]
