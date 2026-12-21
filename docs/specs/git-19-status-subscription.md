# feat(webui): push Git status instead of polling

Issue: parent #3068 (own issue filed after review)  
Status: Draft  
Owner: Web UI  
Priority score: 5 | Blocks go-live: no

## Problem
The active panel requests status on a five-second interval (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:304`). This interval is measured in code, not production telemetry. Assume people benefit from faster updates and fewer idle requests.

## Goal and non-goals
Replace panel status polling with a session-daemon status subscription that sends an initial snapshot and updates after local Git or filesystem changes. Non-goals: replacing stash polling or file-tree badge polling (`packages/kollabor-webui/frontend/src/components/code/file-tree.tsx:551`), and fetching remote status automatically.

## Value and priority
| Factor | Scale | Score | Why |
|---|---|---:|---|
| Value | 1–5 | 3 | Provides the stated workflow. |
| Reach | 1–5 | 5 | Estimated from the likely frequency; not measured. |
| Confidence | 1–3 | 2 | Based on code inspection, not user measurement. |
| Effort | 1, 2, 3, 5, 8 | 5 | Estimate includes plugin and host integration. |
| Upkeep | 0–2 | 1 | Git behavior and integration need ongoing care. |

Priority score = 3 x 5 x 2 / (5 + 1) = 5. No go-live blocker has been established.

## User experience
Open Git and see Loading Status until the initial snapshot. Changes appear as snapshots arrive. Hidden panels unsubscribe; returning reconnects and receives a fresh snapshot. On disconnect show a stale notice and retry with bounded backoff; never display stale status as current.

The current panel polls status every five seconds while active (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:304`); status is scoped to the selected workspace (`kollabor/code_service/git.py:241`). The phone app does not load plugin code today (`packages/kollabor-webui/frontend/src/plugins/loader.ts:888`); it cannot use this feature until phone plugin hosting exists.
Desktop: 1 streaming request with initial snapshot; zero periodic HTTP status requests in a healthy visible idle panel. Reconnect is 1 request per attempt with backoff; watcher fallback may run local Git reads but no recurring client requests. Cap each snapshot at 256 KiB; error on overflow. Existing stash polling is separate and stops hidden.
Keyboard: all actions, menus and dialogs are reachable and operable with Tab, Enter and Escape; restore focus on close. Provide descriptive accessible names and announce loading, errors and updates. Controls target at least 44 x 44 CSS pixels on touch.

## Surfaces
- Web UI: at 1280 and 820 px keep the existing editor sidebar; at 390 px stack or scroll without clipping. Phone over PhoneLink: unavailable until plugin code can load; do not present a nonfunctional action.
- TUI: N/A: no command, widget or modal changes.
- CLI, slash commands and pipe mode: N/A: unchanged.
- Desktop app and iOS / Android wrappers: desktop uses the web plugin; mobile wrappers inherit the phone plugin limitation.
- Agents and hub: N/A: no new agent tool, prompt, skill or hub message; a remote session uses its own daemon.
- Engine routes and hooks: use the authenticated session bridge; no new public hook event is required. Plugin lifecycle and stream events, if any, remain scoped to the plugin.

## What people see
Loading: “Loading Status…”; empty: “No changes.”; disconnected: “Status Disconnected. Reconnecting…”; failed: “Could not load status.”; recovery: “Status updated.”

## Contract
Add a session-authenticated daemon stream bridged by the engine, scoped to session and validated workspace; events are `{type: "snapshot", generation, revision, status}` or `{type: "error", code}`. Register watcher before initial read, reconcile after registration, debounce and serialize reads, send monotonic revisions and coalesce full snapshots. Watch worktree, index, HEAD and refs including linked-worktree Git dirs; detect overflow or unsupported watches, mark stale and reconcile with a bounded daemon-side fallback timer while subscribed. Close on hide, disable, session end or workspace change. Fence late events and mutation responses by session, workspace and revision.

Marcode defines a status stream (Marcode `apps/server/src/vcs/VcsStatusBroadcaster.ts:247`), reference-counts HEAD watchers (Marcode `apps/server/src/vcs/VcsStatusBroadcaster.ts:1333`) and subscribes before reconciliation (Marcode `apps/server/src/vcs/VcsStatusBroadcaster.ts:1386`). Port lifecycle, initial reconciliation and coalescing; drop its automatic remote fetch and project-specific settings.

## Configuration
Reuse global `plugins.git.enabled`, default true, changed in Settings > Plugins; #1673 must implement and verify this built-in switch. Existing daemon policy settings remain authoritative (`kollabor/code_service/settings.py:77`). Limits and action semantics are fixed in code for predictable safety. N/A: no new project setting, environment variable or `/config` command.

## Packaging
Bundled Git plugin, enabled by default and disabled in Settings > Plugins, with its entry at today's Git position (Owner, 2026-12-20). Depends on PLUGIN-GAPS.md gaps 1 (bundled lifecycle), 2 (editor-hosted contribution), 3 (selected workspace and identity), 5 (the #1673 session-code bridge and remote transport), 7 (visibility) and 8 (retention); gap 4 (editor operations) applies where this feature opens or edits editor content. Gap 6 applies only if an engine-local folder route is added; do not validate remote paths on the engine. All new feature code belongs in the plugin; shared host capabilities belong in core.

## Security and privacy
Authorize the session and selected workspace at the daemon, preserve read-only and outside-workspace restrictions, and validate all untrusted paths and refs. The remote session runs Git on its own computer. No secrets are intentionally collected. Git push, if invoked, contacts the configured remote using existing credentials; a relay can see transport metadata and any content not protected by the existing transport. Do not log file contents, diffs or credentials.

## Scenarios
If visible and the watch is healthy, then a filesystem or index change yields a new status. If hidden or disabled, then the stream and watcher are released. If the watch overflows or reconnects, then mark stale and obtain a fresh snapshot before reporting current.

## Failure modes
1. Watch unavailable: fallback reconciliation and visible stale state.
2. Stream disconnected: backoff and resnapshot.
3. Overflow: reconcile.
4. Oversized snapshot: “Status has too many entries.”
5. Root removed: “Folder is not available.”
6. Read-only: stream remains readable.
7. Stale event: discard.
8. Slow consumer: coalesce bounded snapshots.

## Decisions
- Owner, 2026-12-20: ship this feature in the default-on bundled Git plugin at the existing entry and allow disabling it in Settings > Plugins; this preserves placement and makes it optional.
- Owner, 2026-12-20: generated commit messages, PR text and branch names use the Utility profile in Settings > Providers > Profiles, never a hardcoded model. Profile resolution reads the configured Utility job and falls back to Default when no Utility use is set (`packages/kollabor-ai/src/kollabor_ai/jobs.py:82`). This feature generates none of those texts.

## Build plan
Paths below are proposed and must be reconciled with the final #1673 plugin layout before implementation; lanes own only the named files and wait where stated.
1. Plugin daemon: `kollabor/code_service/git.py`, `kollabor/code_service/git.py`; waits for the #1673 session-code bridge; implement watcher and snapshots.
2. Transport host: `packages/kollabor-engine/src/kollabor_engine/routes/code.py`, `packages/kollabor-webui/frontend/src/plugins/sdk.ts`, `packages/kollabor-webui/frontend/src/lib/code-fetch.ts`; waits for #1673, adds authenticated streaming bridge and cancellation.
3. Plugin UI: `bundles/plugins/git/web/src/status-subscription.ts`, `bundles/plugins/git/web/src/git-panel.tsx`; waits for lanes 1 and 2 and replaces status polling.
4. Documentation: `docs/features/code-shell.md`, `changes/<N>.added.md`; waits for behavior and owns only these files. Read `bundles/skills/kollab-development/SKILL.md` before implementation.

## Test plan
Write red-first `tests/unit/test_issue_<N>_status_subscription.py` for daemon behavior and `packages/kollabor-webui/frontend/tests/status-subscription-<N>.test.tsx` for UI, access, errors and stale state. Add host/transport tests in separately named files if those contracts change. Run each new or changed Python test file in a required CI suite 20 times. Exercise real temporary Git repositories, two sessions and selected folders, disabled plugin, read-only and remote-daemon boundaries. Live proof on desktop at 1280, 820 and 390 px; phone proof is blocked until phone plugin loading exists. Sweep editor, Git panel, chat and remote session for regressions. N/A: tmux spec, because the TUI is not touched.

## Measuring success
In a desktop test with an idle visible panel for 60 seconds, observe zero periodic status HTTP requests and updates within 2 seconds after 95% of fixture changes; record network and watcher timestamps.

## Docs, site and changelog
Update `docs/features/code-shell.md` and `docs/reference/agent-guide/components.md` if the host contract changes; add `changes/<N>.added.md`. Add concise in-app help for the new action. README, CLAUDE.md, Learn, What's New, site landing page, site docs, screenshots and demo video: N/A unless the implemented surface changes their existing claims.

## Open questions
None.
