# Pipe Mode Model Turn Cap

Issue: #988

Status: Implemented

Owner: CLI and LLM runtime

## Problem

Pipe runs can continue through repeated model and tool requests until their
timeout. Unattended scripts need a direct bound on provider requests and the
tokens those requests consume.

## Goal and non-goals

`kollab -p --max-turns N` stops after at most N model requests. A model request
that follows tool results counts as another turn. Without the option, existing
pipe behavior remains unlimited except for its timeout. This cap does not
change interactive, service, or agent queue behavior.

## What people see

When the cap is reached, pipe mode displays the reply from the last request,
prints `stopped at the turn limit (N)` to stderr, and exits with code 125. The
JSON result uses status `max_turns` and retains usage collected through the last
request. Code 124 remains reserved for timeout.

## Contract

- CLI option: `--max-turns N`, positive integer, valid only in pipe mode.
- Owning layers: `kollabor/cli.py` parses and passes the cap;
  `kollabor/application.py` scopes it to one pipe run;
  `packages/kollabor-agent/src/kollabor_agent/queue_processor.py` counts model
  requests and ends the capped tool loop; `kollabor/pipe_json.py` serializes the
  stop status.
- Exit codes: 0 finished, 124 timeout, 125 max turns, 1 other JSON pipe error.
- JSON stop status: `max_turns`; usage fields retain their nullable totals.

## Scenarios

- If N is 1 and the first response asks for a tool, then Kollab displays its
  reply, does not run a tool that would require another model request, and exits
  with code 125.
- If N is 2 and the first response asks for a tool, then the tool result may
  inform one more model request before the run stops.
- If no response asks for a tool and the model completes at the cap, then the
  completed reply remains visible and the capped status is reported.
- If no cap is supplied, then the existing tool continuation and timeout
  behavior applies.
- If JSON mode reaches the cap, then it emits one result with status
  `max_turns`, usage from completed requests, and exit code 125.

## Failure modes

- A non-positive or non-integer N is rejected by argument parsing.
- Using `--max-turns` outside pipe mode is rejected before startup.
- Provider errors continue to use the existing error behavior.
- A timeout before the cap keeps exit code 124 and JSON status `timeout`.
- A capped tool response is displayed without executing tools whose result
  cannot be followed by a model request.
- A provider response truncated at the cap is displayed as returned; another
  continuation request is not sent.
- A provider attempt that times out at the cap is not retried; the run exits
  with `max_turns` and no reply from the failed request.

## Decisions

- Use exit code 125 to distinguish the new stop reason from the established
  timeout code 124 and other failures.
- Count provider requests in the queue processor, where tool follow-up requests
  are produced, rather than counting user inputs in the CLI.
- Stop before tools from the capped response run because their results would
  require an additional model request; display that response as the final reply.
- The issue defines the behavior; the implementation owner selected the exit
  code and stop boundary to preserve existing timeout semantics.

## Test plan

- Red-first unit test: `tests/unit/test_issue_988_pipe_turn_cap.py` verifies the
  capped tool-bearing reply is displayed and its tool is not run.
- Red-first unit test: `tests/unit/test_issue_988_pipe_retry_turn_cap.py`
  verifies the last allowed provider attempt is not retried after timeout.
- Tmux spec: `tests/tmux/specs/pipe_max_turns.json` runs a local scripted
  provider and verifies one request, the reply, stderr message, and exit code.
- CLI proof: `kollab --help` lists the new flag.
- Sibling surfaces: JSON status and usage, timeout exit behavior, and no-cap
  default behavior.

## Docs and changelog fragment

- `docs/features/pipe-mode.md`
- `docs/specs/pipe-json-result.md`
- `changes/988.added.md`

## Open questions

None.
