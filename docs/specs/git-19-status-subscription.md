# feat(webui): wait for Git status changes

Issue: parent #3068 (own issue filed after review)  
Status: Draft  
Owner: Web UI  
Priority score: 2.5 | Blocks go-live: no

## Problem
The active panel requests status on a five-second interval (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:304`). This interval is measured in code, not production telemetry. Assume people benefit from faster updates and fewer idle requests.

## Goal and non-goals
Replace panel status polling with a session-daemon long poll that returns an initial snapshot and updates after local Git or filesystem changes. Non-goals: replacing stash polling or file-tree badge polling (`packages/kollabor-webui/frontend/src/components/code/file-tree.tsx:551`), and fetching remote status automatically.

## Value and priority
| Factor | Scale | Score | Why |
|---|---|---:|---|
| Value | 1–5 | 3 | Provides the stated workflow. |
| Reach | 1–5 | 5 | Estimated from the likely frequency; not measured. |
| Confidence | 1–3 | 1 | Based on code inspection, not user measurement. |
| Effort | 1, 2, 3, 5, 8 | 5 | Estimate includes plugin and host integration. |
| Upkeep | 0–2 | 1 | Git behavior and integration need ongoing care. |

Priority score = 3 x 5 x 1 / (5 + 1) = 2.5. No go-live blocker has been established.

## User experience
Open Git and see Loading status until the initial snapshot. Changes appear as snapshots arrive. Hidden panels cancel the wait; returning obtains a fresh snapshot. On disconnect hide the stale list, disable Stage and Commit, show “Status is stale. Reconnecting.” and retry with bounded backoff. A role=status region announces loading and connect or disconnect transitions only; snapshots and retries are silent.

The current panel polls status every five seconds while active and not busy (a mutation in flight) (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:304`); status is scoped to the selected workspace (`kollabor/code_service/git.py:241`). The phone app does not load plugin code today (`packages/kollabor-webui/frontend/src/plugins/loader.ts:888`); it cannot use this feature until phone plugin hosting exists.
Desktop: 1 initial status request, then one held long poll at a time, at most 3 requests per idle minute. Reconnect uses bounded backoff; watcher fallback runs daemon-side Git reads. Cap each Git output stream at 512 KiB and status at 5,000 entries; error on either overflow. Existing stash polling is separate and stops hidden.
Keyboard: all actions, menus and dialogs are reachable and operable with Tab, Enter and Escape; restore focus on close. Provide descriptive accessible names and announce loading and connection transitions only; list refreshes are silent. If the focused row or Stage button disappears, move focus to the named Git panel region. All existing and new controls target at least 44 x 44 CSS pixels on touch. Per-row actions are always visible, real buttons with item-specific accessible names; keyboard users can open rows. The plugin move makes changed-file rows real buttons; place row actions beside, never inside, the row button. Dialogs use `role="dialog"`, `aria-modal` and `aria-labelledby`; initially focus Cancel, trap focus, and restore it to the invoking control if still mounted, otherwise the first item in its list, otherwise the section tab. Focus indicators have at least 3:1 contrast. Opening Git content closes the narrow overlay.

## Surfaces
- Web UI: at 1280 and 820 px keep the existing editor sidebar; below 640 px use the 280 px overlay and scroll inside it. Phone over PhoneLink: unavailable until plugin code can load; do not present a nonfunctional action.
- TUI: N/A: no command, widget or modal changes.
- CLI, slash commands and pipe mode: N/A: unchanged.
- Desktop app and iOS / Android wrappers: desktop uses the web plugin; mobile wrappers inherit the phone plugin limitation.
- Agents and hub: N/A: no new agent tool, prompt, skill or hub message; a remote session uses its own daemon.
- Engine routes and hooks: use the authenticated session bridge; no new public hook event is required. Plugin lifecycle and stream events, if any, remain scoped to the plugin.

## What people see
Recoverable read failures offer “Retry”. A disconnected daemon shows “Connection lost.”
Loading: “Loading status…”; empty: “No changes.”; disconnected: “Status is stale. Reconnecting.”; failed: “Could not load status.”; recovery: “Status updated.”

## Contract
`status_wait {sinceRevision: revision | null}` → `{revision, status}` where status retains the existing status shape; revision is `{epoch: string, counter: integer}`. Counter is between 0 and 2^53−1 inclusive. Successful actions return HTTP 200 in the existing `{success, data}` envelope; errors use the existing error envelope and the codes below. Use POST `/git`; leave `GET_GIT_ACTIONS` unchanged (`packages/kollabor-engine/src/kollabor_engine/routes/code.py:227`).

Add daemon read action `status_wait {sinceRevision: {epoch: string, counter: integer} | null}` to `ACTIONS` and `GIT_READ_ACTIONS` (`kollabor/code_service/git.py`). `code_call` returns one answer (`kollabor/state/interface.py:270`); follow the terminal poll pattern (`packages/kollabor-engine/src/kollabor_engine/routes/code.py:575`). The daemon keeps a workspace-scoped watcher and a revision `{epoch, counter}`: epoch is a fresh daemon-start ID and counter is a non-negative bounded integer. A changed epoch forces a fresh snapshot. The watcher returns a full bounded status snapshot when revision changes or after 25 seconds. Register before the initial read and reconcile afterwards; serialize reads and revision assignment. Include revision in status and mutation responses. A mutation cancels the held wait and bumps the revision. Fence responses by session, workspace and revision. Read branch, upstream and ahead/behind from the same `git status --porcelain=v2 -z --branch` call as the file list. Watch only the selected worktree and its Git metadata directories, which may lie outside the workspace, reported by `rev-parse --git-dir` and `--git-common-dir`; reconcile every 5 seconds while active if watching is unavailable. Overflow or lost watch marks status stale until a fresh snapshot. Use `require_repo: true`, preserve the existing entry-count limit and 512 KiB Git output cap (`kollabor/code_service/git.py:30`, `:280`). Give the wait transport a deadline above the 25-second hold plus the 30-second read timeout. Cancellation propagates to `_run_git` and terminates its process group (SIGTERM, then SIGKILL after 2 seconds). Cancel on hide, disable, session end or workspace change, including any in-flight Git read; release the watcher and fallback timer.

Marcode defines a status stream (Marcode `apps/server/src/vcs/VcsStatusBroadcaster.ts:247`), reference-counts HEAD watchers (Marcode `apps/server/src/vcs/VcsStatusBroadcaster.ts:1333`) and subscribes before reconciliation (Marcode `apps/server/src/vcs/VcsStatusBroadcaster.ts:1386`). Port lifecycle, initial reconciliation and coalescing; drop its automatic remote fetch and project-specific settings.

An older daemon returns 400 `unknown_action` (`kollabor/code_service/git.py:428`); show “Restart this agent to use Status Subscription.” Do not retry `status_wait`; fall back to the existing five-second `status` polling while active and not busy. Each new action raises `GitRequestError(status, code, message)`; reuse `git_failed`, `unknown_action`, `read_only`, `git_read_only` and `path_outside_workspace` where applicable. Reads use the 30-second `GIT_TIMEOUT` (`kollabor/code_service/git.py:29`).

No new error codes are required; preserve `git_output_too_large` and `git_timeout`.

## Configuration
Reuse global `plugins.git.enabled`, default true, changed in Settings > Plugins; #1673 must implement and verify this built-in switch. Existing daemon policy settings remain authoritative (`kollabor/code_service/settings.py:77`). Limits and action semantics are fixed in code for predictable safety. N/A: no new project setting, environment variable or `/config` command.

## Packaging
Bundled Git plugin, enabled by default and disabled in Settings > Plugins, with its entry at today's Git position (Owner, 2026-12-20). #1673 must deliver: bundled lifecycle, editor-hosted contribution, selected workspace and session identity, scoped session-code bridge with remote transport, visibility and retention; editor operations are required where content opens or changes. Do not validate remote paths on the engine. Panel UI belongs in `bundles/plugins/git/web/`, with entry `bundles/plugins/git/web/src/index.tsx`; Git actions belong in the core daemon `ACTIONS` table (`kollabor/code_service/git.py:407`). The scoped session-code bridge allows exactly the names in `ACTIONS` and `GIT_READ_ACTIONS` in `kollabor/code_service/git.py` for the `git` operation, plus the existing file-tree status read. It never permits direct file-write operations or terminal access. Feature actions are added only to those tables. Named Git actions may themselves write files. The first-party plugin runs in the page: this scope prevents mistakes, not malicious plugin code; third-party sandboxing is out of scope.

## Security and privacy
Authorize the session and selected workspace at the daemon, preserve read-only and outside-workspace restrictions, and validate all untrusted paths and refs. The remote session runs Git on its own computer. No secrets are intentionally collected. Git push, if invoked, contacts the configured remote using existing credentials; a relay can see transport metadata and any content not protected by the existing transport. Render Git-derived strings and content as text, never raw HTML. Git and hook output can contain secrets. Show it only in this session’s panel and never log request or response bodies, except that the confirmed review diff enters the chat transcript as described in spec 20. Do not promise redaction.

## Scenarios
If visible and the watch is healthy, then a filesystem or index change yields a new status. If hidden or disabled, then the wait is cancelled and the watcher is released. If the watch overflows or reconnects, then mark stale and obtain a fresh snapshot before reporting current.

## Failure modes
1. Watch unavailable: fallback reconciliation and visible stale state.
2. Wait disconnected: backoff and resnapshot.
3. Overflow: reconcile.
4. Oversized snapshot: preserve `git_output_too_large` and the existing entry-limit message; byte overflow says “Status is too large to show.”
5. Root removed: “Folder is not available.”
6. Read-only: status wait remains readable.
7. Stale response: discard.
8. Slow consumer: coalesce bounded snapshots.

## Decisions
- Owner, 2026-12-20: ship this feature in the default-on bundled Git plugin at the existing entry and allow disabling it in Settings > Plugins; this preserves placement and makes it optional.
- Owner, 2026-12-20: generated commit messages, PR text and branch names use the Utility profile in Settings > Providers > Profiles, never a hardcoded model. Profile resolution reads the configured Utility job and falls back to Default when no Utility use is set (`packages/kollabor-ai/src/kollabor_ai/jobs.py:82`). This feature generates none of those texts.

## Build plan
Paths below are proposed and must be reconciled with the final #1673 plugin layout before implementation. Follow the build order and shared-file serialization in `docs/specs/git-plugin.md`; each lane owns only its named files. Step 0: mockup approved by the owner before any code.
1. Plugin daemon: `kollabor/code_service/git.py`, `kollabor/code_service/__init__.py`; implement watcher, read allowlist and snapshots.
2. Transport host: `packages/kollabor-engine/src/kollabor_engine/routes/code.py`, `packages/kollabor-webui/frontend/src/plugins/sdk.ts`, `packages/kollabor-webui/frontend/src/lib/code-fetch.ts`; waits for #1673, uses the authenticated request bridge and cancellation for long polls.
3. Plugin UI: `bundles/plugins/git/web/src/status-subscription.ts`, `bundles/plugins/git/web/src/git-panel.tsx`; waits for lanes 1 and 2 and replaces status polling.
4. Documentation: `docs/features/code-shell.md`, `docs/reference/agent-guide/components.md`, `changes/<N>.added.md`; waits for behavior and owns only these files. Read `bundles/skills/kollab-development/SKILL.md` before implementation.

## Test plan
Provide a Retry button for recoverable read failures; never automatically retry an uncertain write. Test the restart message and focus restoration.
Write red-first `tests/unit/test_issue_<N>_status_subscription.py` for daemon behavior and `packages/kollabor-webui/frontend/tests/status-subscription-<N>.test.tsx` for UI, access, errors and stale state. Rewrite `packages/kollabor-webui/frontend/tests/git-status-race-2100.test.tsx` and `packages/kollabor-webui/frontend/tests/git-background-polling-2100.test.tsx` for long polling, preserving race and lifecycle coverage. Keep `packages/kollabor-webui/frontend/tests/git-selector-polling-2100.test.tsx` for the separate selector polling. Coordinate the existing-test exception with the plugin migration lane. Add host/transport tests in separately named files if those contracts change. Run each new or changed Python test file in a required CI suite 20 times. Test cancellation kills the Git child, daemon restart invalidates revisions, fallback polling works, and 5,000 short paths fit while oversized output fails. Exercise real temporary Git repositories, two sessions and selected folders, disabled plugin, read-only and remote-daemon boundaries. Live proof on desktop at 1280, 820 and 390 px; phone proof is blocked until phone plugin loading exists. Sweep editor, Git panel, chat and remote session for regressions. Create and run a JSON tmux verification spec under `tests/tmux/specs/` (`CLAUDE.md:258`).

## Measuring success
In a desktop test with an idle visible panel for 60 seconds, observe at most 3 status requests and at most one held request at a time; record network requests, daemon reads and watcher timestamps, including a 5,000-path fixture sized to fit 512 KiB and a separate oversized fixture that must fail.

## Docs, site and changelog
Update `docs/features/code-shell.md` and `docs/reference/agent-guide/components.md` if the host contract changes; add `changes/<N>.added.md`. Add concise in-app help for the new action. README, CLAUDE.md, Learn, What's New, site landing page, site docs, screenshots and demo video: N/A unless the implemented surface changes their existing claims.

## Open questions
None.
