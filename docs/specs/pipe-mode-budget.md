# Pipe-mode token and cost budgets

Issue: #990  
Status: Implemented  
Owner: CLI

## Problem
Unattended pipe runs have no token or spend limit and can continue making provider requests until their wall-clock timeout.

## Goal and non-goals
Allow each pipe invocation to set a maximum total input-plus-output token count or known USD cost. Budgets apply to one invocation and stop that invocation after the model response that reaches the limit. This does not change interactive runs or the persistent usage-ledger budget alerts.

## What people see
`kollab -p --max-tokens N` and `kollab -p --max-cost USD` stop a run after a response reaches the requested limit. The final reply remains visible. A cost limit with an unpriced model reports the unknown price and makes no model request.

## Contract
Both positive numeric options are valid only in pipe mode. Their usage totals come from the usage ledger's `build_turn_record` representation, accumulated only for requests in this invocation. JSON results use status `budget` and a dedicated nonzero exit code when a budget stops the run. Without either flag, existing pipe behavior and output remain unchanged.

## Scenarios
- If reported ledger input plus output tokens meet or exceed `--max-tokens`, then no later model request is made and the last response is returned.
- If known ledger cost meets or exceeds `--max-cost`, then no later model request is made and the last response is returned.
- If the selected model has no known price and `--max-cost` is set, then the run reports the unknown price before requesting a response.
- If neither option is set, then pipe mode follows its existing completion, timeout, and error behavior.
- If usage needed to evaluate a limit is unavailable, then the run does not treat missing usage or pricing as zero.

## Failure modes
Invalid, zero, or negative limits are rejected during argument parsing. Cost cannot be checked for an unpriced model and aborts before the request. A response without token usage cannot establish the token budget total. A response without known pricing cannot establish cost. Existing provider errors and timeout statuses retain their current result and exit behavior.

## Decisions
Use the issue's requested ledger accounting and per-run scope. Reuse the existing pipe JSON result's `budget` status and assign budget stops exit code 3. Unknown prices never count as zero.

## Test plan
Red-first unit coverage proves CLI acceptance and validation, token and cost budget stops after a response, unpriced models stop before a request, and no-flag behavior is unchanged.

## Docs and changelog fragment
Update `docs/features/pipe-mode.md` and add `changes/990.added.md`.

## Open questions
None.
