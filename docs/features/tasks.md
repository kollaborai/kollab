# Task System Architecture

The hub has two task management systems that serve different purposes.

## System 1: Task Ledger (compaction-proof persistence)

Location: plugins/hub/task_ledger.py

TaskCards are JSON files on disk. They get injected into agent context
on every turn, so they survive compaction. Use these for long-running
multi-agent coordination where you need task state to persist across
turns.

Pending replies share the task ledger and expire after 24 hours. The ledger
keeps only known reply fields and prunes malformed timestamps so one corrupt
entry cannot block the remaining replies.
Each agent's Hub reminder shows only the replies it requested. A task
completion report clears matching replies for that task and assignee even if
the requester is busy; an acknowledgement alone does not clear them.

Unreadable cards are skipped while readable cards remain available. Active-task
context and `/hub tasks list` or `/hub tasks mine` show a warning when a read
skips cards, so a partial view is not presented as complete. The cron scanner
continues processing readable due cards and logs unreadable cards at warning
level. `/hub work` also lists readable open cards and marks the TaskLedger
result unavailable when any card cannot be read, so a partial list is not
reported as complete or empty.

`/hub work` also marks its open-card count partial when a card cannot be read.
The displayed count includes readable cards only. `/hub status` counts readable
cards too and adds a warning that the task ledger is incomplete.

When the task folder itself cannot be read, the same places say so instead of
reporting no tasks. Nothing is changed or deleted. Once the folder is readable
again, the next read shows every task.

Tools (registered in plugins/hub/plugin.py):

- task_checkpoint — report progress on a task
- task_snooze — quiet reminders without changing task status
- task_complete — mark a task done
- task_reject — send a finished task back to its worker (reviewing agents)
- task_approve — optional: a finished task counts as approved when its result
  reaches the reviewer; this adds a note and makes it final

Every role can use task_snooze, task_reject and task_approve, also when its
`tools` list leaves them out: the hub asks for them itself.

## System 2: Work Queue (lightweight dispatch)

Location: plugins/hub/coordinator.py (queue state and sweep);
plugins/hub/plugin.py (commands and integration)

A simple FIFO queue for dispatching work items to agents. Slots are
persisted and claimed by agents. When the TaskLedger and agent identity are
available, each queue item is paired with a durable TaskLedger card; the slot
remains the dispatch unit. Claiming a linked card marks its slot assigned so
stale sweeps skip claimed work. Completed slots retire unconditionally. A
pending slot retires when its linked TaskLedger card is terminal (`done`,
`failed`, `closed`, `cancelled`, or `obsolete`), or when every explicitly linked
GitHub ref is terminal. Assigned slots are never retired.

When a linked card is active and an explicit upstream ref becomes terminal, the
slot keeps its current status and records an idempotent `stale_upstream_note`;
a pending slot remains pending. Assignment is made only by a claim, never
inferred from a card's assignee. Legacy slots with neither explicit refs nor a
linked TaskLedger card are report-only: their prose is not parsed and their
refs are not inferred or backfilled.

Tools:

- hub_queue — add a work item to the shared queue
- hub_claim — claim a work item (first come first served)
- hub_work — view current queue and assignments

## When to Use Which

- Multi-step agent coordination → Task Ledger
- Tracking deploy phases across turns → Task Ledger
- Quick one-shot dispatch → Work Queue
- Assigning independent work items → Work Queue

## Example Usage

Assign a tracked task:
  `<hub_task_assign>directive here</hub_task_assign>`

Checkpoint progress:
  `<hub_task_checkpoint id="abc123">progress note</hub_task_checkpoint>`

Quiet reminders while continuing the work:
  `<task_snooze id="abc123" minutes="30"/>`

Complete a task:
  `<hub_task_complete id="abc123">summary of work done</hub_task_complete>`

Add to queue without upstream references (the legacy body-only form):
  `<hub_queue>description of work item</hub_queue>`

Associate explicit GitHub issues or pull requests with the queued work:
  `<hub_queue upstream_refs="#123,#456">description of work item</hub_queue>`

`upstream_refs` is optional. The queue does not infer references from the
work description; only explicitly supplied refs are used by stale-queue cleanup.

The manual `/hub queue` command accepts only a task description and does not
pass `upstream_refs`. Slots created through that command therefore have no
GitHub refs and are not retired based on issue or pull-request state (a pending
slot can still retire when its linked TaskLedger card becomes terminal). Use the
`hub_queue` tool with explicit refs when GitHub-ref stale cleanup is needed.

Claim next item:
  `<hub_claim>item-id</hub_claim>`

View queue:
  `<hub_work/>`

## TaskCard Format

TaskCards live in the hub session directory. Each card has:

- id — unique task identifier
- description — what needs doing
- status — active / standby / paused / done / failed / qa_review / closed
- assignee — agent identity working on it
- history — list of checkpoint updates
- snoozed_until — reminder suppression deadline, when set

Agents read task state directly from disk, so it survives context
compaction and session restarts within the same hub session.

## Reminder Behavior

Active tasks can generate cron reminders and checkpoint nudges. If an agent is
still working but needs quiet, `task_snooze` suppresses those reminders for the
requested interval without changing the task status or removing the task from
the system prompt. A single snooze is capped at one hour and does not reset the
task's cron time-to-live clock.

Use a checkpoint to report progress, `task_snooze` to defer reminders, and
`task_complete` to request completion/QA. Snoozing is not a substitute for
finishing or closing the task.

Task completion reports and review decisions use Hub message routing, including
remote agent handles. A task tool reports when its notification could not be
sent. Task ledgers are local to a computer, so a remote reviewer should message
the worker to request rework instead of using `task_reject` on a card it cannot
access.
