"""An untouched ChatGPT model picker must defer to the account catalog (#2662)."""

import pytest

from kollabor.panels.setup import SetupPanel
from tests.unit.test_issue_2662_chatgpt_best_model import _finish
from tests.unit.test_setup_chatgpt_oauth_finish import FakeSetupContext


@pytest.mark.asyncio
async def test_untouched_picker_uses_the_accounts_best_model(monkeypatch):
    monkeypatch.setattr(
        "kollabor.panels.setup.load_model_suggestions",
        lambda _provider: ["gpt-6-luna"],
    )
    description = await SetupPanel().describe(FakeSetupContext(), {})
    model_field = next(
        field
        for step in description["steps"]
        for field in step["fields"]
        if field["path"] == "oauth_model"
    )

    model, queried = await _finish(
        monkeypatch, {"oauth_model": model_field["value"]}, ["gpt-6.3-astra"]
    )

    assert model == "gpt-6.3-astra"
    assert queried == [("access-secret", "account-123")]
