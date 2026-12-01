# Pipe approval mode

Issue: #991  
Status: Implemented  
Owner: CLI and permissions

## Problem
Scripts cannot choose the tool approval policy for one pipe run. They inherit the configured mode and can wait indefinitely for an interactive confirmation that is not available.

## Goal and non-goals
Allow a pipe run to select one of the existing approval modes without changing saved configuration, and make an approval-required tool call return promptly. Voice and web sessions retain their current behavior.

## What people see
`kollab -p --approval MODE` accepts `confirm_all`, `default`, `auto_approve_edits`, or `trust_all`. A blocked tool result says it needs approval.

## Contract
The CLI owns the `--approval` argument. The pipe startup path applies it to the process's `PermissionManager` with persistence disabled and enables its non-waiting approval behavior only for the pipe run.

## Scenarios
- If a pipe run selects `trust_all`, tools that the existing trust-all mode permits run without a prompt.
- If a pipe run selects `confirm_all`, a tool requiring approval returns a “needs approval” result without waiting for input.
- If a pipe run selects `default`, its existing risk rules determine which tools need approval; those that need it return promptly.
- If a pipe run selects `auto_approve_edits`, edits remain auto-approved and tools requiring approval return promptly.
- If a pipe run selects any mode, saved configuration remains unchanged.
- If a voice or web session starts, its approval behavior remains unchanged.

## Failure modes
- An unsupported mode is rejected by argparse with the accepted choices.
- A missing mode value is rejected by argparse.
- A tool requiring approval in pipe mode is denied with a clear result instead of waiting.
- A tool blocked by the existing risk rules remains blocked.
- A saved approval mode is not overwritten by the per-run option.

## Decisions
- The option is applied only inside `start_pipe_mode`, so a process that launches a voice or web session does not inherit this policy.
- The permission manager denies an approval-required pipe tool call before opening the confirmation callback; the result uses the existing tool denial path.

## Test plan
`tests/unit/test_issue_991_pipe_approval.py` covers CLI parsing, all four mode outcomes, unchanged config, and a confirmation callback that is never awaited for an approval-required pipe call.

## Docs and changelog fragment
Update `docs/features/pipe-mode.md`; add `changes/991.added.md`.

## Open questions
None.
