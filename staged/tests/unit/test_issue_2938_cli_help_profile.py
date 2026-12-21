"""The CLI model override example uses the profile created by sign-in."""

from types import SimpleNamespace
from unittest.mock import MagicMock

from kollabor.cli import parse_arguments
from kollabor_ai.oauth.profile import save_openai_oauth_profile


def test_help_model_override_example_uses_openai_login_profile(capsys):
    manager = MagicMock()
    manager.get_profile.return_value = None
    manager._profiles = {}
    tokens = SimpleNamespace(account_id=None, access_token="test-token")
    profile = save_openai_oauth_profile(manager, tokens, "gpt-6-luna")

    args = parse_arguments(plugin_classes=[], argv=["--help"])
    args._parser.print_help()
    help_text = capsys.readouterr().out

    assert f"kollab --llm {profile} --model gpt-6-luna --effort max" in help_text
    assert "kollab --login openai" in help_text
