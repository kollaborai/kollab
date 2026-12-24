"""Config save failures expose actionable storage errors for issue #2813."""

from __future__ import annotations

import errno
import logging
from pathlib import Path

import pytest

import kollabor_config.service as config_service_module
from kollabor_config.service import ConfigService

STORAGE_ERROR = (
    "Not enough disk space or storage quota to save configuration. "
    "Free space or increase the quota, then retry."
)
GENERIC_ERROR = "The configuration could not be saved. Check permissions and retry."


def _service(tmp_path: Path) -> ConfigService:
    path = tmp_path / "config.json"
    path.write_text("{}", encoding="utf-8")
    return ConfigService(path, fast_mode=True, initialize=False)


@pytest.mark.parametrize(
    "error_number",
    [errno.ENOSPC, *([errno.EDQUOT] if hasattr(errno, "EDQUOT") else [])],
)
def test_save_key_maps_storage_errors_and_successful_retry_clears_them(
    tmp_path, monkeypatch, caplog, error_number
):
    service = _service(tmp_path)
    path = "/private/config.json"
    real_write_text_atomic = config_service_module.write_text_atomic

    def fail_write(_path, _contents):
        raise OSError(error_number, "sensitive storage detail", path)

    monkeypatch.setattr(config_service_module, "write_text_atomic", fail_write)
    with caplog.at_level(logging.ERROR, logger="kollabor_config.service"):
        assert service.save_key("test.value", "new") is False

    assert service.get_config_error() == STORAGE_ERROR
    assert "sensitive storage detail" not in caplog.text
    assert path not in caplog.text
    assert service.config_manager.config.get("test", {}).get("value") is None

    monkeypatch.setattr(
        config_service_module, "write_text_atomic", real_write_text_atomic
    )
    assert service.save_key("test.value", "new") is True
    assert service.get_config_error() is None
    service.shutdown()


@pytest.mark.parametrize("error_number", [errno.EIO, None])
def test_save_key_keeps_generic_error_for_other_os_errors(
    tmp_path, monkeypatch, error_number
):
    service = _service(tmp_path)

    def fail_write(_path, _contents):
        if error_number is None:
            raise OSError("private path and details")
        raise OSError(error_number, "private path and details", "/private/config.json")

    monkeypatch.setattr(config_service_module, "write_text_atomic", fail_write)

    assert service.save_key("test.value", "new") is False
    assert service.get_config_error() == GENERIC_ERROR
    service.shutdown()
