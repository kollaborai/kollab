import sys

import pytest

from kollabor.cli import parse_arguments


@pytest.mark.parametrize("value", ["9" * 400, str(int(sys.float_info.max) + 1)])
@pytest.mark.parametrize("execute", [False, True])
def test_cleanup_rejects_unrepresentable_retention(value, execute, capsys):
    argv = ["--cleanup-projects", "--retention-days", value]
    if execute:
        argv.append("--execute")
    with pytest.raises(SystemExit) as exc:
        parse_arguments(plugin_classes=[], argv=argv)
    assert exc.value.code == 2
    assert "--retention-days" in capsys.readouterr().err


def test_representable_and_missing_retention_values_are_accepted():
    for value in (0, 14, int(sys.float_info.max)):
        args = parse_arguments(plugin_classes=[], argv=["--retention-days", str(value)])
        assert args.retention_days == value
    assert parse_arguments(plugin_classes=[], argv=[]).retention_days is None
