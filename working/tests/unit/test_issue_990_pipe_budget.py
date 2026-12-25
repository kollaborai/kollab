import pytest

from kollabor.cli import parse_arguments
from kollabor.pipe_json import PipeBudget


def test_pipe_cli_accepts_token_and_cost_caps():
    args = parse_arguments([], ["-p", "--max-tokens", "200", "--max-cost", "0.25"])

    assert args.max_tokens == 200
    assert args.max_cost == 0.25


@pytest.mark.parametrize("option,value", [("--max-tokens", "0"), ("--max-cost", "-1")])
def test_pipe_cli_rejects_nonpositive_budgets(option, value):
    with pytest.raises(SystemExit):
        parse_arguments([], ["-p", option, value])


def test_token_budget_uses_usage_rows_and_stops_after_reaching_limit():
    budget = PipeBudget(max_tokens=10)

    budget.record_usage({
        "provider": "openai",
        "model": "gpt-test",
        "usage_source": "provider",
        "input_tokens": 6,
        "output_tokens": 4,
    })
    response = budget.response({"clean_response": "last answer"})

    assert budget.token_total == 10
    assert response["turn_complete"] is True
    assert budget.stop_reason == "budget"


def test_cost_budget_stops_on_known_ledger_cost():
    budget = PipeBudget(
        max_cost=0.00002,
        price_table={
            "gpt-test": {
                "prompt_per_million": 1000,
                "completion_per_million": 1000,
            }
        },
    )
    budget.record_usage({
        "provider": "openai",
        "model": "gpt-test",
        "usage_source": "provider",
        "input_tokens": 10,
        "output_tokens": 10,
    })

    assert budget.cost_total >= 0.00002
    assert budget.response({"clean_response": "last answer"})["turn_complete"] is True
    assert budget.stop_reason == "budget"


def test_cost_budget_rejects_unpriced_model_before_request():
    budget = PipeBudget(max_cost=1.0, price_table={})

    message = budget.preflight("unknown-provider", "unknown-model")

    assert message and "price" in message.lower()
    assert budget.request_count == 0


def test_no_pipe_budget_keeps_response_unchanged():
    budget = PipeBudget()
    response = {"clean_response": "ok"}

    assert budget.response(response) is response
    assert budget.stop_reason is None
