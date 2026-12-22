# Pipe JSON result

Issue: #890  
Status: Draft  
Owner: CLI

## Problem
Scripts cannot distinguish a completed pipe response from a timeout or provider failure, or inspect its usage and tools.

## Goal and non-goals
Offer a machine-readable result for a single pipe run; preserve default text output.

## What people see
`echo 'say ok' | kollab -p --json` writes one JSON object to stdout.

## Contract
The object contains `result` (reply text), `status` (`finished`, `timeout`, `max_turns`, `budget`, or `error`), `error` (text or null), `tool_calls` (objects with `name` and `success`), `usage` (`input_tokens`, `output_tokens`, `cost_usd`, each nullable), and `session` (conversation ID or null). Unknown accounting is null. Exit codes are 0 for finished, 124 for timeout, 125 for `max_turns`, 3 for budget, and 1 for error. A model request after a tool result counts toward `--max-turns`.

## Scenarios
If a run completes, return its final reply and status. If it times out or fails, return its partial result and failure status with a nonzero exit. If a token or cost budget is reached after a response, return that last reply with `budget` status and exit code 3.

## Failure modes
Provider configuration failure, request failure, rejected input, startup failure, and timeout all produce an error or timeout object; unavailable usage or session remains null.

## Decisions
The requester selected `--json` and the existing pipe lifecycle owns the result.

## Test plan
Red-first unit tests cover finished, timeout and error, unknown accounting, tools, and stdout isolation. An isolated event-bus probe checks priced accounting and ACP events. Run the new file 20 times and related pipe tests. Live provider proof requires credentials.

## Docs and changelog fragment
Update pipe usage documentation and `changes/890.added.md`.

## Accounting and interrupted replies
Partial streamed reply text is retained on timeout. Each token total and its cost
is unknown when any contributing request omitted the corresponding count.
