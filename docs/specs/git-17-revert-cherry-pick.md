# feat(webui): revert and cherry-pick from the log

Issue: parent #3068 (own issue filed after review)  
Status: Draft  
Owner: Web UI  
Priority score: 2 | Blocks go-live: no

## Problem
A person cannot invoke revert or cherry-pick from the existing Log row; it opens a commit patch (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:180`, `packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:390`). Frequency is unknown; assume occasional use.

## Goal and non-goals
Start one confirmed revert or cherry-pick for a selected commit and make conflicts visible. Non-goals: batch operations, automatic conflict resolution, force updates and merge-commit parent selection.

## Value and priority
| Factor | Scale | Score | Why |
|---|---|---:|---|
| Value | 1–5 | 4 | Provides the stated workflow. |
| Reach | 1–5 | 2 | Estimated from the likely frequency; not measured. |
| Confidence | 1–3 | 1 | Based on code inspection, not user measurement. |
| Effort | 1, 2, 3, 5, 8 | 3 | Estimate includes plugin and host integration. |
| Upkeep | 0–2 | 1 | Git behavior and integration need ongoing care. |

Priority score = 4 x 2 x 1 / (3 + 1) = 2. No go-live blocker has been established.

## User experience
Open Log, open the always-visible “Actions for commit <hash>” button outside the row button, select Revert Commit or Cherry-Pick Commit, review the full commit ID and branch, and confirm. Require a clean index and working tree, refuse affected ignored files, require no operation in progress, and require a non-merge commit. The UI disables the action for an affected dirty editor buffer and shows “Save or close <file> first.” Plugin lane 2 provides `dirtyPathsUnder(root)` to read this page’s editor store. Other browser windows are not seen. On conflict, retain Git’s operation state and open the conflict resolver when enabled; otherwise list conflicted files for resolution outside Kollab; refresh status and log after completion.

The current panel polls status every five seconds while active and not busy (a mutation in flight) (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:304`); status is scoped to the selected workspace (`kollabor/code_service/git.py:241`). The phone app does not load plugin code today (`packages/kollabor-webui/frontend/src/plugins/loader.ts:888`); it cannot use this feature until phone plugin hosting exists.
Desktop: status and Log requests may run in parallel, 1 sequential confirmation action and 1 log refresh after success. Limit responses to 256 KiB; reject larger results. Status polls every 5 seconds while active and not busy (a mutation in flight); stash polling remains separate.
Keyboard: all actions, menus and dialogs are reachable and operable with Tab, Enter and Escape; restore focus on close. Provide descriptive accessible names and announce loading, errors and updates. All existing and new controls target at least 44 x 44 CSS pixels on touch. Per-row actions are always visible, real buttons with item-specific accessible names; keyboard users can open rows. The plugin move makes changed-file rows real buttons; place row actions beside, never inside, the row button. Dialogs use `role="dialog"`, `aria-modal` and `aria-labelledby`; initially focus Cancel, trap focus, and restore it to the invoking control if still mounted, otherwise the first item in its list, otherwise the section tab. Focus indicators have at least 3:1 contrast. Opening Git content closes the narrow overlay.

## Surfaces
- Web UI: at 1280 and 820 px keep the existing editor sidebar; below 640 px use the 280 px overlay and scroll inside it. Phone over PhoneLink: unavailable until plugin code can load; do not present a nonfunctional action.
- TUI: N/A: no command, widget or modal changes.
- CLI, slash commands and pipe mode: N/A: unchanged.
- Desktop app and iOS / Android wrappers: desktop uses the web plugin; mobile wrappers inherit the phone plugin limitation.
- Agents and hub: N/A: no new agent tool, prompt, skill or hub message; a remote session uses its own daemon.
- Engine routes and hooks: use the authenticated session bridge; no new public hook event is required. Plugin lifecycle and stream events, if any, remain scoped to the plugin.

## What people see
Recoverable read failures offer “Retry”. A disconnected daemon shows “Connection lost.”
Loading: “Loading commits…”; empty: “No commits yet.”; Menu: “Revert Commit”, “Cherry-Pick Commit”. Confirmation: “Apply this commit to the current branch?” or “Revert this commit on the current branch?” Buttons: “Confirm”, “Cancel”. Failure: “Could not apply commit.” for cherry-pick and “Could not revert commit.” for revert. Conflict: “Conflicts need resolution. Resolve them here or abort the operation outside Kollab.” Hook failure: “Git hook failed. Check the output before retrying.”

## Contract
`revert_commit` and `cherry_pick_commit` each take `{commit: full_oid, expectedHead: full_oid}` and return `{ok: boolean, head: full_oid | null, conflicts: string[], sequencer: string | null}`. Successful actions return HTTP 200 in the existing `{success, data}` envelope; errors use the existing error envelope and the codes below. Use POST `/git`; leave `GET_GIT_ACTIONS` unchanged (`packages/kollabor-engine/src/kollabor_engine/routes/code.py:227`).

Add `revert_commit` and `cherry_pick_commit` to `ACTIONS` as daemon actions with a full verified commit object ID and expected HEAD. Reject merge commits, dirty state, ignored files at any affected path, active sequencers, outside-workspace effects and read-only policies; run Git with argument arrays, no shell and no automatic push. Before any write, run `git diff-tree --root --no-commit-id --name-only -r -z --no-renames <commit>` against `_workspace_prefix` and the configured outside-workspace policy (`kollabor/code_service/git.py:572`); check every NUL-delimited path; fail closed when the check fails. Use the OS file lock on `<git-common-dir>/kollab-write.lock` through `kollabor_config.file_lock.locked_file`, built by the plugin spec daemon lane, and recheck expected HEAD under it. Every Git write and editor save in the repository takes it across sessions and daemons; disable Confirm in flight. External Git writers are not protected by this lock. After a successful operation check the new commit parent against expected HEAD; on mismatch report an unknown outcome and refresh. Return `ok: false`, conflict paths and sequencer state separately from ordinary failure, preserving Git state. Refuse Commit while `CHERRY_PICK_HEAD` or `REVERT_HEAD` exists, checking refs as well as sequencer files. Hook failure leaves the state Git produced; inspect and refresh it before any retry. Refresh status after the operation. Commit-creating operations use a 300-second timeout, retain and show hook output; timeout means outcome unknown, so refresh before retry and never retry automatically.

Marcode detects cherry-pick/revert sequencer state (Marcode `apps/server/src/vcs/GitVcsDriverCore.ts:4082` and `:4135`) and blocks unsuitable commits (Marcode `apps/server/src/vcs/GitVcsDriverCore.ts:4245`); port those state checks, drop its selected-file commit workflow. No matching row action was established in the inspected reference.

An older daemon returns 400 `unknown_action` (`kollabor/code_service/git.py:428`); hide the affected feature control and show “Restart this agent to use Revert and Cherry-Pick.” Do not retry it. Each new action raises `GitRequestError(status, code, message)`; reuse `git_failed`, `unknown_action`, `read_only`, `git_read_only` and `path_outside_workspace` where applicable. Reads use the 30-second `GIT_TIMEOUT` (`kollabor/code_service/git.py:29`).

New error codes: `head_changed` (409), `operation_in_progress` (409), `dirty_worktree` (409), and `unsupported_merge_commit` (400).

## Configuration
Reuse global `plugins.git.enabled`, default true, changed in Settings > Plugins; #1673 must implement and verify this built-in switch. Existing daemon policy settings remain authoritative (`kollabor/code_service/settings.py:77`). Limits and action semantics are fixed in code for predictable safety. N/A: no new project setting, environment variable or `/config` command.

## Packaging
Bundled Git plugin, enabled by default and disabled in Settings > Plugins, with its entry at today's Git position (Owner, 2026-12-20). #1673 must deliver: bundled lifecycle, editor-hosted contribution, selected workspace and session identity, scoped session-code bridge with remote transport, visibility and retention; editor operations are required where content opens or changes. Do not validate remote paths on the engine. Panel UI belongs in `bundles/plugins/git/web/`, with entry `bundles/plugins/git/web/src/index.tsx`; Git actions belong in the core daemon `ACTIONS` table (`kollabor/code_service/git.py:407`). The scoped session-code bridge allows exactly the names in `ACTIONS` and `GIT_READ_ACTIONS` in `kollabor/code_service/git.py` for the `git` operation, plus the existing file-tree status read. It never permits direct file-write operations or terminal access. Feature actions are added only to those tables. Named Git actions may themselves write files. The first-party plugin runs in the page: this scope prevents mistakes, not malicious plugin code; third-party sandboxing is out of scope.

## Security and privacy
Authorize the session and selected workspace at the daemon, preserve read-only and outside-workspace restrictions, and validate all untrusted paths and refs. The remote session runs Git on its own computer. No secrets are intentionally collected. Git push, if invoked, contacts the configured remote using existing credentials; a relay can see transport metadata and any content not protected by the existing transport. Render Git-derived strings and content as text, never raw HTML. Git and hook output can contain secrets. Show it only in this session’s panel and never log request or response bodies, except that the confirmed review diff enters the chat transcript as described in spec 20. Do not promise redaction.

On timeout, stop the Git process with SIGTERM, then SIGKILL after 2 seconds. Never delete `.git/index.lock`. If a later write fails on that lock, show “Git left a lock file. Remove .git/index.lock if no other Git command is running.” Refresh after an uncertain write and never retry it automatically.

## Scenarios
If the tree is clean and HEAD still matches, then confirmation starts the requested operation. If the tree is dirty or HEAD moved, then no operation starts. If Git reports a conflict, then leave its state intact and show instructions.

## Failure modes
1. Dirty tree: “Working tree must be clean.”
2. Changed HEAD: “HEAD changed. Try again.”
3. Merge commit: “Merge commits are not supported.”
4. Read-only: show the daemon refusal unchanged.
5. Hook failure: show the operation-specific error and hook output; retain Git state and refresh before retry.
6. Conflict: preserve sequencer and show conflict message.
7. Disconnect: refresh before any retry, never retry the mutation automatically.

## Decisions
- Editor: conflicts open the resolver when enabled; otherwise list files for outside resolution. This keeps the two workflows consistent.
- Owner, 2026-12-20: ship this feature in the default-on bundled Git plugin at the existing entry and allow disabling it in Settings > Plugins; this preserves placement and makes it optional.
- Owner, 2026-12-20: generated commit messages, PR text and branch names use the Utility profile in Settings > Providers > Profiles, never a hardcoded model. Profile resolution reads the configured Utility job and falls back to Default when no Utility use is set (`packages/kollabor-ai/src/kollabor_ai/jobs.py:82`). This feature generates none of those texts.

## Build plan
Paths below are proposed and must be reconciled with the final #1673 plugin layout before implementation. Follow the build order and shared-file serialization in `docs/specs/git-plugin.md`; each lane owns only its named files. Step 0: mockup approved by the owner before any code.
1. Plugin backend: `kollabor/code_service/git.py`; waits for the #1673 session-code bridge and implements safe Git mutations.
2. Plugin UI: `bundles/plugins/git/web/src/log-actions.tsx`, `bundles/plugins/git/web/src/git-panel.tsx`; waits for lane 1 and adds confirmation and refresh.
3. Documentation: `docs/features/code-shell.md`, `docs/reference/agent-guide/components.md`, `changes/<N>.added.md`; waits for behavior and owns only these files. Read `bundles/skills/kollab-development/SKILL.md` before implementation.

## Test plan
Provide a Retry button for recoverable read failures; never automatically retry an uncertain write. Test the restart message and focus restoration.
Write red-first `tests/unit/test_issue_<N>_revert_cherry_pick.py` for daemon behavior and `packages/kollabor-webui/frontend/tests/revert-cherry-pick-<N>.test.tsx` for UI, access, errors and stale state. Add host/transport tests in separately named files if those contracts change. Run each new or changed Python test file in a required CI suite 20 times. Test renames across the workspace boundary, unusual path bytes, ignored files, the page-only dirty buffer gate and unseen buffers in other windows, concurrent HEAD movement and sequencer refs. Exercise real temporary Git repositories, two sessions and selected folders, disabled plugin, read-only and remote-daemon boundaries. Live proof on desktop at 1280, 820 and 390 px; phone proof is blocked until phone plugin loading exists. Sweep editor, Git panel, chat and remote session for regressions. Create and run a JSON tmux verification spec under `tests/tmux/specs/` (`CLAUDE.md:258`).

## Measuring success
In a fixture repository, 100% of clean single-parent revert and cherry-pick operations produce the expected commit and 100% of stale or dirty attempts leave it unchanged, measured on desktop.

## Docs, site and changelog
Update `docs/features/code-shell.md` and `docs/reference/agent-guide/components.md` if the host contract changes; add `changes/<N>.added.md`. Add concise in-app help for the new action. README, CLAUDE.md, Learn, What's New, site landing page, site docs, screenshots and demo video: N/A unless the implemented surface changes their existing claims.

## Open questions
None.
