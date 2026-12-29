# /goal — durable session goals with bounded continuation

Spec: [docs/specs/goal-command-harnesses.md](../specs/goal-command-harnesses.md)
(three adversarial review rounds included; round-3 gates are acceptance
criteria).

A goal is a user-owned objective plus a continuation, verification, budget,
and stop contract for one conversation. The daemon owns goal state and
continuation; TUI clients observe it. Exactly one unfinished goal may exist
per conversation (`conversation_uid` — durable across `/resume`, unlike the
rotating session id).

Goal execution is currently unavailable for ACP profiles, including
`codex-cli` and `claude-code`: Kollab's goal driver is not yet connected to
the harness-owned reporting, evidence, and usage boundary. The Codex ACP
adapter exposes its own goal extension, which Kollab does not yet integrate.
Create and resume commands explain this before starting a turn; switch to a
native provider profile to run the goal. Existing goals remain inspectable
and can be paused or cleared.
The missing ACP integration is tracked in [issue #496](https://github.com/kollaborai/kollab/issues/496).

Each submitted image set belongs to its specific goal request and conversation.
If creation is refused or interrupted, `/goal pending` lists the retained image
requests, including after a daemon restart. Retry one explicitly with
`/goal retry <id> <objective>` (the objective may include `--budget`), or remove
it with `/goal discard <id>`. A later text-only goal never inherits those images.
If a response is lost, `/goal requests` also lists requests that already
created a goal. Retrying a committed request reports that goal instead of
creating another; a different objective or budget is rejected.
Image submissions carrying a client request ID can also be replayed with the
same ID and input: while its binding is retained, they return the original
pending request or creation receipt. Reusing the ID for different input or
another conversation is refused while the binding exists. The saved binding
survives restart; while a discarded request's binding is retained, replay
cannot recreate it, so use a new submission to send those images again.

**Replay window.** A client request ID's saved binding is kept as follows:

- *Pending*: kept for as long as the request is pending, however long that is,
  including across restarts. It leaves only when the request is discarded or
  creates a goal.
- *Committed or discarded*: kept for 7 days from that moment
  (`ATTACHMENT_SUBMISSION_REPLAY_S`). A replay inside the window gets the
  original receipt (the goal it created, or "discarded"); it never creates a
  second goal or brings a discarded request back. The window starts when the
  request settles, not when it was first submitted.
- *After the window*: the binding is deleted (at the next submission, and when
  the daemon opens its store), so storage holds only pending and recently
  settled IDs. The same ID is then an ordinary new submission: a client that
  replays a week-old, already discarded ID stages a new pending request and
  the command can be dispatched again. If the earlier goal has been cleared
  or completed, this can create another goal with the same objective; the old
  goal itself is unchanged. Use a fresh ID for a new submission unless
  intentionally resubmitting after the replay window.
- Another conversation, or different input, with a saved ID is still refused
  inside the window and never sees its receipt; after the window the ID is free.
- The binding stores a hashed client request ID and input fingerprint, the
  conversation ID, an internal request ID, and the settle time. It never stores
  command text, image data or artifact paths.
A replay's receipt is returned only to that response, without taking over or
cancelling the original goal's private reply. A new goal checks a pre-admission
cancellation before saving its images.
`/goal clear` clears the active goal without discarding other requests. Images
submitted with a control command are retained as a pending request; the
control does not run. Resubmit the control without images to execute it.
Discard removes the pending request, not the content-addressed artifact file:
other goals or requests may reference the same file. Those files remain in the
project's goal artifact directory until separately cleaned up. If the server
reports that images could not be saved, no pending request was created; reattach
the original images before resubmitting.
Native goal turns send their attached images to image-capable models.

## Commands

```text
/goal [--turns N] [--time N] [--budget N] <objective>  create and schedule a goal
/goal                           show the active goal and next action
/goal show                     show the active goal in full
/goal pause                    stop continuation at the next safe boundary
/goal resume [--budget N] [--turns N] [--time N]  resume after a stop
/goal clear                    clear the goal, keep history
/goal history [N]              list recent finished goals (default 10)
/goal pending                  list this conversation's pending image requests
/goal requests                 list pending requests and creation receipts
/goal retry <id> <objective>   create a goal with one pending image request
/goal discard <id>             remove one pending image request
```

Control subcommands are daemon-side state operations: they work while a turn
is processing (routed ahead of the `is_processing` gate), and pause/clear
record a durable stop intent immediately, applied at the next safe boundary.
If a driver stops while a storage error prevents saving its paused state, the
goal may still be marked active; `/goal resume` schedules that stopped driver
again once storage is available.
Time ceilings are total active seconds. If a goal has used its current time
ceiling, `/goal resume` requires `--time N` with a value greater than the time
already used; the new value replaces the total ceiling.
When an automatic time or turn cap stops a goal, `/goal` status names the
matching `--time N` or `--turns N` option in its next-action line.
Attach clients execute `/goal` daemon-side through the `state.goal_command`
RPC — the daemon owns the conversation identity, store, and driver, and
`goal.state_changed` events stream back over the attach socket.
Web goal replies are private to the submitting request. The legacy
`POST /sessions/{session_id}/message` API must include the `conversation_uid`
returned by that session's `/history`; the daemon refuses a goal if the
conversation changed before admission. The assistant transport carries the
same identity in its state. Revoking a phone closes its in-flight private
goal streams as well as its ordinary event streams. Clients connected to a
daemon without private goal replies must update before submitting a goal.
`--` is the end-of-options delimiter for objectives beginning with `--`.

## How it works

- **Loop**: each goal turn runs on the existing queue-processor path (the
  same machinery as Hub continuation — no second provider loop). After a
  turn settles, a guarded checklist decides whether one more round may
  dispatch: stop intents, typed outcome (`ok|cancelled|error` only `ok`
  continues), empty input queue, no pending work, provider health, budget
  admission, and configured bounds.
- **Watchdog**: every session that runs its own conversation checks its goal
  once a minute (an attach window leaves this to its daemon; pipe mode skips
  it). An active goal that no loop is driving (the provider was down when it
  yielded, or you `/resume`d into its conversation) is scheduled again. A turn
  that is still running counts as pending work, so the goal waits for it to
  settle, and the checklist above still decides whether a turn may dispatch.
  A goal whose last turn was cut off (an attempt dispatched and never settled,
  as when a daemon dies mid-turn) is never re-run on its own: that work is
  ambiguous. Once the process that dispatched it is gone, the watchdog pauses
  the goal with the reason; check that work, then `/goal resume`.
- **Bounds**: no turn or active-time limit by default; per-request token
  accounting; budgets are dispatch gates
  with documented in-flight overshoot; resumed budgets are total ceilings.
  Provider errors pause the goal after one failed turn (the queue records
  `last_turn_error`; the driver maps it to a typed error outcome) — a goal
  never burns turns against a dead endpoint.
- **Evidence**: the runtime records every tool result of a goal turn.
  Completion requires `goal_report` citing refs the runtime itself
  recorded (provenance), produced after the last mutating tool call of the
  turn (freshness), committed only after the whole tool batch settles.
  Refs re-cited don't count (dedup). Objectives without a registered
  deterministic checker complete as **model-declared**, labeled as such
  everywhere.
- **Blockers**: same blocker 3× (or two blockers alternating over 6 turns)
  with no new evidence → `blocked`. New evidence resets the run.
- **Steering (§9.3)**: every goal turn injects one refreshed internal
  context item (`[goal context]` — objective, turn N/limit, budget, blocker
  state, standing policy). Never a synthetic user message.
- **Crash safety**: dispatch intent is committed (`goal_attempts` row)
  before provider submission; lease epochs fence stale owners; a crashed
  daemon's unsettled attempt recovers as **ambiguous** → goal pauses for
  reconciliation and is never automatically re-executed.
- **Attachments**: pasted images are promoted from the process-local
  ephemeral store into `goals/artifacts/<sha256>.<ext>` before creation is
  acknowledged; a missing/corrupt artifact at rehydration pauses the goal
  with `artifact_missing` instead of continuing without it.

## The goal_report tool

```xml
<goal_report kind="complete" version="12" reason="tests pass">
pytest: 12 passed :: full suite green after the fix
</goal_report>
```

One evidence `ref :: claim` per line. Registered through the unified tool
pipeline (`register_plugin_tag`/`register_plugin_handler`), so hooks and
permissions apply. Prose claiming "done" is never completion.

## Storage

`~/.kollab/projects/<encoded>/goals/goals.db` (SQLite, WAL) + `artifacts/`.
Tables: `goals`, `goal_events` (append-only), `goal_attempts`,
`goal_evidence`, `goal_attachment_requests`, `goal_attachment_submissions`.
Submission keys and input fingerprints are hashed; no image bytes or artifact
paths enter the submission table, and settled rows expire after the replay
window above. Pending request references are
consumed and a creation receipt is recorded in the same transaction that
creates their goal. A partial unique index enforces one unfinished goal per
conversation at the storage layer.

## Configuration

`kollabor.goals.enabled` (default `true`) gates the layer. Disabling leaves
`GoalStore` readable so finished/active goals stay inspectable.

Change these settings in TUI `/config` > Goals or web Settings > Goals:

- `goals.auto_turn_limit` and `goals.auto_time_limit_s`: default `0`, unlimited.
  Positive values limit turns or active seconds. Existing goals keep their stored limits.
- `goals.token_budget`: default `0`, no token budget for new goals.
- `goals.reviewer_enabled`: default `true`; set false to skip review.
- `goals.reviewer_prompt`: default empty, using the bundled prompt; set custom text to replace it.
- `goals.reviewer_profile`: default empty, using the active goal profile; choose a profile name to override it.

`/goal --turns N --time N --budget N <objective>` sets limits for one goal;
zero means unlimited, and `--time` takes seconds or a duration such as `90m` or `4h`. On a completion report, the tool-free reviewer reads the
objective, cited evidence and recent transcript. `MET` completes the goal;
`NOT MET` continues with the missing items; `IMPOSSIBLE` blocks the goal.
The verdict line is requested after your prompt too, so an edited prompt cannot
break it. A provider error is retried twice; if the reviewer still fails, the
error is logged and the original completion is accepted.

## Status vocabulary

`active | paused | blocked | usage_limited | budget_limited | complete |
cleared` — each stop state renders a distinct next action; none auto-retry.

## Verification

- `tests/unit/test_goal_store.py` — store, concurrency, P0 crash harness
- `tests/unit/test_goal_service.py` — state machine, evidence, bounds
- `tests/unit/test_goal_driver.py` — steering/evidence/boundary wiring
- `tests/tmux/specs/goal-command.json` — live command surface
