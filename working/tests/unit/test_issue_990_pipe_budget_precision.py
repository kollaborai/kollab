from kollabor.pipe_json import PipeBudget


def test_cost_cap_below_ledger_rounding_precision():
    budget = PipeBudget(
        max_cost=0.000000001,
        price_table={
            "gpt-test": {
                "prompt_per_million": 0.001,
                "completion_per_million": 0.001,
            }
        },
    )
    budget.record_usage(
        {
            "provider": "openai",
            "model": "gpt-test",
            "usage_source": "provider",
            "input_tokens": 1,
            "output_tokens": 1,
        }
    )

    response = budget.response({"clean_response": "last answer"})

    assert budget.cost_total >= budget.max_cost
    assert response.get("turn_complete") is True
