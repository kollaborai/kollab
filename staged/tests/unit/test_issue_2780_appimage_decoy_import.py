"""Keep the AppImage decoy test importable when CI runs it alone."""

from importlib import import_module


def test_appimage_decoy_module_imports_from_unit_package() -> None:
    import_module("unit.test_issue_2780_appimage_decoy")
