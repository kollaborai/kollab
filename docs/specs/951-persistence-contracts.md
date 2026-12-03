# Agent State Persistence Contracts

Issue: #951  
Status: Implemented  
Owner: Kollab maintainers

## Problem

Configuration, Hub state, and engine handover state have different owners and
recovery needs, but their callers need a consistent rule: a failed read or write
must not look like missing data or a successful save. Issues #913 and #947–#950
record synthetic reproductions at older revisions; they do not establish live
incidents. The current implementation includes focused fixes and regression
coverage for those cases. This contract also records the remaining scoped gap
found here: independently constructed scratchpad writers did not share a lock.

## Goal and non-goals

Set practical read, write, recovery, and concurrency expectations for the
user/agent state stores inventoried below. Give future regression tests a
repeatable failure-injection matrix and show what has and has not been exercised.

This is not a blanket rewrite of every persistence format, a database migration,
or a promise of survival through power loss, faulty storage, or filesystems that
do not honor the platform's rename and lock semantics.

## What people see

- A missing optional state file is an empty/new state only where that store
  explicitly defines first use that way.
- A malformed or unreadable file is reported as an error. The ordinary update
  path leaves the original bytes available for recovery.
- A storage tool reports failure when it cannot persist the requested change.
- A successful atomic replacement means the new contents are visible to later
  readers; it does not by itself promise that directory metadata survived a
  sudden power loss.

## Contract

### Read and write outcomes

| Condition | Caller contract |
|---|---|
| Missing optional file | Use the store's documented empty/default value. Do not imply a later save succeeded until the write returns success. |
| Unreadable file | Return or raise a bounded error that identifies the store and failure class without embedding its contents, credentials, or sensitive paths. Do not treat it as empty. |
| Malformed or invalid-schema file | Preserve original bytes and report the validation failure. Ordinary updates, pruning, and automatic refreshes must not replace it. |
| Write failure before replacement | Report failure. With sibling-temp atomic writes, the old target remains visible; clean up temporary files when safe. |
| Failure after replacement or uncertain durability | Reconcile memory from the visible file or report uncertainty. Do not restore stale memory over a replacement that may already be installed. |
| Explicit recovery | Require an explicit user/operator action with a validated candidate and a conflict check against the target observed at load. Preserve a backup or original bytes when the store's recovery flow promises it. |

Store-specific deliberate recovery, such as valid-prefix recovery for a task
ledger, must name the accepted prefix, preserve unknown tail bytes for diagnosis,
and have direct tests. It is not a general license to discard malformed data.

### Transactions and concurrency

A read-modify-write operation holds one lock from the initial read through
validation, merge, replacement, and in-memory result update. Independent field
updates must reload the latest state while holding that lock. All writers of a
shared file use the same stable sidecar lock path; locking the replaced data-file
inode does not serialize later writers after atomic rename. The lock must span
processes when multiple Kollab processes can write the same file. A Python
`threading.Lock` may supplement this for one object but does not replace the
sidecar lock.

Atomic replacement protects readers from a partially written target. It does not
serialize read-modify-write transactions by itself. File and directory sync
behavior is store-specific and must be tested at each boundary the implementation
claims. POSIX and Windows behavior differs; network, cloud-sync, removable, and
other filesystems may not provide local-filesystem locking or rename guarantees.
Do not make stronger claims without a supported platform/filesystem contract and
an integration test there.

Private state (configuration, session state, scratchpad contents, and lock files
that guard it) uses owner-only permissions where the platform supports them.
Logs and tool errors contain no raw configuration, notes, task payloads, or
credential material. Backup restoration validates the candidate and checks that
the target has not changed since it was inspected. Scratchpad clearing and its
size-based truncation are intentional loss policies; they do not authorize
silently losing data after a storage error.

### Store inventory

This inventory covers the user/agent state paths related to #913 and #947–#950,
plus their shared writer relationships. It is not an audit of every cache,
transcript, database, plugin file, or generated artifact in the repository.

| Store and owner | Criticality and writers | Read-modify-write, recovery, and concurrency | Evidence / remaining scope |
|---|---|---|---|
| Layered user/project configuration — `packages/kollabor-config/` (`ConfigLoader`, `ConfigService`, `ConfigManager`) | High: settings may include provider credentials. App startup, settings UI, CLI, and plugin/config updates can write overlapping paths. | A malformed/unreadable layer is tracked separately from absence. Saves use a stable `<name>.lock`, compare the loaded snapshot, and atomically replace. Backup restore validates JSON, permissions, and whether the target changed. | #947; `tests/unit/config/test_unreadable_config_preservation.py`, `test_unreadable_config_sibling_writers.py`, and config save tests. Platform-specific permission behavior remains filesystem-dependent. |
| Hub session state — `plugins/hub/session_state.py` | High for agent continuity. Hub lifecycle and `state_update` tool can update the same vault; separate Hub processes may share a vault. | `SessionStateManager` uses a stable private sidecar lock across load/validate/merge/write, atomic text replacement, and explicit errors for unreadable or invalid state. Missing means first use; explicit clear is intentional deletion. | #950; `tests/unit/test_hub_session_state_persistence.py` and tool tests. Directory-entry durability is not guaranteed by the shared helper. |
| Hub scratchpad — `plugins/hub/scratchpad.py` | Medium: temporary notes survive compaction/rebirth; Hub tools, compaction/rebirth readers, and separately constructed writers use the vault. `clear` and oldest-character truncation are intentional loss. | Uses `write_text_atomic` and the stable private `.scratchpad.md.lock` sidecar for write, append, read, and clear. Append reads and replaces under one lock. Missing means empty; other read/write errors propagate to truthful tool failures. | #949 and #951; `tests/unit/test_hub_scratchpad_storage_failures.py` and `tests/unit/test_issue_951_persistence_locking.py`. Locking across actual separate OS processes is provided by `locked_file`; the new regression stresses independent store instances in threads. |
| Hub task ledger and pending replies — `plugins/hub/task_ledger.py` | High for coordinated agent work. Multiple Hub actors/processes update per-task files and shared pending-reply/dispatch envelopes. Pending replies expire by policy; task records do not become empty merely on read failure. | Per-file sidecar locks serialize mutations and atomic replacement publishes complete envelopes. Pending-reply mutations reject unreadable data; readers may have a deliberate valid-prefix view, which must not authorize destructive rewrite of unknown tail bytes. | #913 plus `tests/unit/test_hub_task_ledger_corrupt_tails.py`, `test_hub_task_ledger_partial_reads.py`, and lifecycle/locking tests. Broader process-topology coverage is an assigned follow-up to the Hub maintainers. |
| Web UI engine handover manifest — `packages/kollabor-engine/src/kollabor_engine/handover.py` | High while engine ownership changes: concurrent engines must not orphan or double-own agent sessions. Engine processes coordinate through a held sidecar lock. | Custom manifest write performs file sync, atomic replace, and parent-directory sync where supported. A pre-replace failure restores prior memory; a directory-sync failure after replacement keeps the installed rows in memory and reports uncertain durability. | #948; `packages/kollabor-engine/tests/test_handover.py` injects replace, file-sync, and directory-sync failures. Restart/reownership tests cover representative live/stopped agents. |

**Uncovered inventory assignment:** Kollab maintainers own a separate audit of
SQLite-backed goals, local conversation/context persistence, and plugin-owned
state. Those formats and owners differ from the file stores above; no coverage is
claimed by this issue. Add each family to this inventory before changing its
recovery or concurrency contract.

### Shared helper evaluation

`kollabor_config.atomic_write.write_text_atomic` and
`write_bytes_atomic` create a sibling temporary file, sync file contents, and
atomically replace the destination. They are appropriate for the inventoried
plain-file writes when their symlink and permission behavior matches the store.
They do not take a transaction lock, validate existing contents, compare a stale
read snapshot, or sync the parent directory. Therefore they cannot alone prevent
lost updates, protect unreadable originals, or promise power-loss durability.
Handover retains a custom writer because its owner protocol needs explicit
post-replace directory-sync handling.

`kollabor_config.file_lock.locked_file` supplies cross-process advisory locking
on supported POSIX and Windows local filesystems. Callers choose the lock path,
mode, and privacy. For atomic replacement, use a stable sibling lock path rather
than locking the data inode. Advisory locks only coordinate cooperating writers;
they are not a defense against an unrelated process that ignores the lock.

## Scenarios

- If an optional scratchpad is absent, a read returns `(empty)`; if reading it
  fails, the tool returns failure and does not say `(empty)`.
- If a session-state or configuration file is malformed, then a normal update
  reports an error and leaves the original bytes untouched until explicit repair.
- If two processes append to the same scratchpad, then each append reads the
  latest content and both entries remain, subject to the documented size limit.
- If two session-state writers update different fields, then the second writer
  merges into the latest file instead of restoring a stale snapshot.
- If atomic replacement succeeds but a later directory sync fails, then callers
  treat the installed file as potentially visible and do not write stale memory
  over it.
- If an operator restores a configuration backup after the target changed since
  inspection, then restoration refuses and preserves both candidates.

## Failure modes

The reusable matrix below applies to each store at its public store API and, where
a tool or settings boundary exists, at that caller boundary. Use only temporary
synthetic files, inject failure at the actual filesystem operation, and assert
both the caller result and bytes/memory after the operation. Never use real user
state in fault tests.

| Injected condition | Required assertion | Representative evidence |
|---|---|---|
| Missing file / first write | Store-specific empty/default result; successful first write is observable after reopening. | Scratchpad, session-state and config tests. |
| Malformed bytes or invalid schema | Read is distinguishable from missing; ordinary mutation fails; original bytes unchanged. | #913, #947, #950 regression suites. |
| Read permission/I/O/partial-read failure | Caller sees bounded error; no empty fallback is persisted. | Config and session-state error tests; add cases when new store readers are introduced. |
| Temp creation, write, flush, or file-sync failure before replace | Operation fails; old target remains; temporary artifact is cleaned up when safe. | Atomic config/session/scratchpad tests. |
| Replace failure | Operation reports failure; old target and in-memory state remain consistent. | Scratchpad handler failure test and handover replace test. |
| Directory-sync failure after replace | Visible replacement and memory agree, or caller receives explicit uncertainty; later write must not resurrect stale data. | Handover post-replace test. Shared helper users make no directory-sync guarantee. |
| Restart/reopen after failure | Reader sees valid old or valid new content according to the recorded replacement point, never a fabricated empty value. | Session-state, task-ledger, and handover reopen tests. |
| Two cooperating writers, same record / different fields | Lock covers read through commit; updates are not silently lost; duplicate/idempotent semantics remain store-specific. | Config sibling writers, task-ledger locking, session-state concurrent updates, scratchpad independent writers. |
| Recovery candidate and concurrent target change | Recovery validates candidate, detects stale target, preserves original and backup bytes on conflict. | Config explicit backup/restore tests. |

A new store should add a test file beside its suite with a name for the issue,
exercise its actual public read/update boundary, and include only the failure
points its implementation claims to handle. This matrix is reusable as a test
plan, not a shared mocking framework: the correct fault injection point differs
between a JSON parser, a sidecar transaction, and a store with directory sync.

## Decisions

- **Kollab maintainers, per issue #951:** missing is distinct from unreadable or
  malformed; ordinary writes do not replace unknown content. This preserves the
  recovery opportunity demonstrated by #913, #947, and #950.
- **Kollab maintainers, per issue #951:** use existing atomic-write and lock
  helpers where their semantics fit; retain narrow store-specific behavior for
  stronger handover durability or deliberate recovery. Atomic rename is not a
  transaction and is not a power-loss promise.
- **Kollab maintainers, per issue #951:** scratchpad is ephemeral by product
  policy only for explicit clear and size truncation. Storage failure is not an
  allowed loss policy; independent writers now share one stable sidecar lock.

## Test plan

Red-first regression: `tests/unit/test_issue_951_persistence_locking.py` fails
when independently constructed scratchpads append concurrently because their
per-instance locks do not serialize the read-modify-write operation. It passes
with the stable sidecar lock. Existing linked-issue suites cover their respective
malformed/read/write, tool-result, replacement, and recovery cases; the matrix
above maps these to required assertions and names the remaining coverage gaps.

## Docs and changelog fragment

- `docs/features/persistence-contracts.md`
- `docs/specs/951-persistence-contracts.md`
- `changes/951.fixed.md`

## Open questions

The filesystem guarantees of network and cloud-sync locations are not established
by this contract. The app does not claim those locations support cooperating
cross-process locks or atomic replacement. Broader SQLite, transcript, and
plugin-state inventory is assigned to Kollab maintainers and remains outside this
issue's verified scope.
