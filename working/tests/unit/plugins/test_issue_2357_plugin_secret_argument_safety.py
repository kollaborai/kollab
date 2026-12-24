"""Secret values accidentally attached to plugin secret options are never echoed."""

import pytest

from kollabor_plugins.cli import main


def test_secret_value_attached_to_replace_option_is_not_echoed(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["secret", "demo", "TOKEN", "--replace=sensitive-value"])

    captured = capsys.readouterr()
    output = str(exc.value) + captured.out + captured.err
    assert "sensitive-value" not in output
