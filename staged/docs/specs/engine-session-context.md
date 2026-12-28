# Engine session context and compaction actions

Issue: #1681  
Status: Implemented  
Owner: Kollab Engine

## Problem

The web UI needs a per-session context reading and a way to ask one session's
daemon to compact now. The engine already owns session-to-daemon routing, while
the daemon owns the context snapshot and compaction operation.

## Goal and non-goals

Add session-scoped engine routes and typed web API methods for reading context
usage and invoking Compact Now. Support native snapshots and ACP harness usage.
Threshold writes and web UI components are outside this lane.

## What people see

`GET /sessions/{session_id}/context` returns token counts and compaction status.
`POST /sessions/{session_id}/compact` returns the daemon's Compact Now result.
An existing session without a running daemon receives HTTP 409 with
`{"detail":"Session daemon is not running"}`.

## Contract

`GET /sessions/{session_id}/context` returns:

```json
{
  "used": 42000,
  "window": 200000,
  "hard_cap": 180000,
  "threshold": 150000,
  "threshold_source": "automatic",
  "estimated": true,
  "status": "idle",
  "source": "daemon"
}
```

Native fields map without changing meaning from
`get_context_compaction_snapshot`: used from `current_prompt_tokens`, window
from `model_context_window_tokens`, hard cap from `hard_cap_tokens`, threshold
from `automatic_compaction_threshold_tokens`, estimate from
`current_prompt_tokens_estimated`, and status from `compaction_status`.
Unavailable snapshot values remain `null`; the status is `unavailable` when
the daemon says the snapshot is unavailable.

ACP sessions use the engine session's `acp_usage.used` and `acp_usage.size` for
`used` and `window`; other numeric policy fields are `null`, `estimated` is
`false`, `status` is `available` when both usage numbers are present and
`unavailable` otherwise, and `source` is `acp`.

`POST /sessions/{session_id}/compact` calls
`session.state.compact_command("now")` and returns `{"result": <RPC result>}`.
Unknown sessions remain 404. Routes that need a daemon return 409 when it is
not alive. RPC errors return 502 with a plain error detail.

Web client methods are `getSessionContext(sessionId): Promise<SessionContext>`
and `compactSession(sessionId): Promise<CompactSessionResponse>`.

## Scenarios

- If a live native daemon has a context snapshot, then the context route maps
  its current usage, policy values, estimate flag, and status into the response.
- If a live ACP session reports usage, then `used`/`window` come from its
  harness and the source is `acp`.
- If an ACP session has no complete usage pair, then the context route reports
  `status: unavailable` and retains missing values as null.
- If a session has no live daemon, then either route answers 409.
- If Compact Now succeeds, then the route returns the RPC result unchanged in
  the `result` field.
- If the daemon RPC fails, then the route answers 502 with an actionable plain
  error detail.

## Failure modes

1. Unknown session: HTTP 404, `Session not found`.
2. Session daemon absent or stopped: HTTP 409, `Session daemon is not running`.
3. Snapshot RPC failure: HTTP 502, `Context status unavailable`.
4. Snapshot reports unavailable: HTTP 200 with null values and
   `status: unavailable`.
5. Compact RPC failure: HTTP 502, `Compact Now failed`.
6. ACP usage is partial or absent: HTTP 200, null missing counts and
   `status: unavailable`.

## Decisions

- The daemon remains authoritative for native context and compaction; engine
  routes use the session's existing remote state client.
- ACP context is read from the engine session's mirrored harness usage, as the
  harness rather than the native context-compaction plugin owns those counts.
- The API wraps the compact RPC string as `result` to leave room for a stable,
  typed response and preserve the daemon's text verbatim.

## Test plan

- Red-first engine route tests cover native snapshot mapping, ACP mapping,
  stopped daemons and successful Compact Now.
- Run the new test file 20 times, then the engine package suite and Ruff on
  changed Python files.
- Run `npx tsc --noEmit` for the frontend API type additions.
- Sibling surface: the separate web UI lane owns the context bar and Compact
  button; no components change here.

## Docs and changelog fragment

- `docs/specs/engine-session-context.md`
- `changes/1681.added.md`

## Open questions

None.
