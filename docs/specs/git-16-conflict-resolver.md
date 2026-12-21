# feat(webui): conflict resolver

Issue: parent #3068 (own issue filed after review)  
Status: Draft  
Owner: Web UI  
Priority score: 1.67 | Blocks go-live: no

## Problem
People resolving merge conflicts must leave the panel to inspect and resolve files. The status response carries porcelain status codes (`kollabor/code_service/git.py:253`, `kollabor/code_service/git.py:277`); the current panel groups staged, changed and untracked files (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:441`). No frequency has been measured; assume conflicts are occasional.

## Goal and non-goals
List unmerged files and let a person inspect base, ours and theirs, edit the result and resolve it. Non-goals: automatic merging, binary merge, changing stash behavior or fixing #3065, #3076, #3077 or #3078.

## Value and priority
| Factor | Scale | Score | Why |
|---|---|---:|---|
| Value | 1–5 | 5 | Provides the stated workflow. |
| Reach | 1–5 | 2 | Estimated from the likely frequency; not measured. |
| Confidence | 1–3 | 1 | Based on code inspection, not user measurement. |
| Effort | 1, 2, 3, 5, 8 | 5 | Estimate includes plugin and host integration. |
| Upkeep | 0–2 | 1 | Git behavior and integration need ongoing care. |

Priority score = 5 x 2 x 1 / (5 + 1) = 1.67. No go-live blocker has been established.

## User experience
Open Changes, select a conflicted file, inspect Base, Ours, Theirs and Result, choose Take Ours, Take Theirs or Take Both per conflict, edit and Save Result, then Mark Resolved. Take Both inserts ours followed by theirs with their existing line endings; it is offered only for text conflict hunks. Saving does not stage; Mark Resolved stages only after the saved result is verified and the user confirms.

The current panel polls status every five seconds while active and not busy (a mutation in flight) (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:304`); status is scoped to the selected workspace (`kollabor/code_service/git.py:241`). The phone app does not load plugin code today (`packages/kollabor-webui/frontend/src/plugins/loader.ts:888`); it cannot use this feature until phone plugin hosting exists.
Desktop: 1 status request before the list; opening a file adds 1 sequential content request; save and mark each add 1. Cap each content response at 512 KiB; oversized files are unsupported. Existing status polls every 5 seconds while active, stops hidden; stash polling remains separate.
Keyboard: all actions, menus and dialogs are reachable and operable with Tab, Enter and Escape; restore focus on close. In Result, Tab inserts text by default. Name Ctrl+M under the pane as the Monaco tab focus toggle. When enabled, Tab and Shift+Tab leave the pane. Provide descriptive accessible names and announce loading, errors and updates. All existing and new controls target at least 44 x 44 CSS pixels on touch. Per-row actions are always visible, real buttons with item-specific accessible names; keyboard users can open rows. The plugin move makes changed-file rows real buttons; place row actions beside, never inside, the row button. Dialogs use `role="dialog"`, `aria-modal` and `aria-labelledby`; initially focus Cancel, trap focus, and restore it to the invoking control if still mounted, otherwise the first item in its list, otherwise the section tab. Focus indicators have at least 3:1 contrast. Opening Git content closes the narrow overlay.

## Surfaces
- Web UI: at 1280 px show panes side by side; at 820 px and below show one pane at a time with a segmented switch. Opening Git content closes the narrow overlay. Phone over PhoneLink: unavailable until plugin code can load; do not present a nonfunctional action.
- TUI: N/A: no command, widget or modal changes.
- CLI, slash commands and pipe mode: N/A: unchanged.
- Desktop app and iOS / Android wrappers: desktop uses the web plugin; mobile wrappers inherit the phone plugin limitation.
- Agents and hub: N/A: no new agent tool, prompt, skill or hub message; a remote session uses its own daemon.
- Engine routes and hooks: use the authenticated session bridge; no new public hook event is required. Plugin lifecycle and stream events, if any, remain scoped to the plugin.

## What people see
Recoverable read failures offer “Retry”. A disconnected daemon shows “Connection lost.”
Loading: “Loading conflicts…”; empty: “No conflicts.”; failure: “Could not load conflicts.” Buttons: “Take Ours”, “Take Theirs”, “Take Both”, “Save Result”, “Mark Resolved”, “Cancel”. Name each Take button with its action, hunk number, total hunks and file path. Dirty-text warning: “Discard unsaved changes?” Confirmation: “Mark this file resolved?” Confirm with “Mark Resolved”. For binary, missing stage, rename/delete or unsupported encoding: “Resolve this conflict outside Kollab.”

## Contract
`conflicts {}` → `{files: [{path, stages}]}`; `conflict_content {path}` → `{base, ours, theirs, stages, version}`; `save_conflict_result {path, stages, version, content}` → `{version}`; `resolve_conflict {path, stages, version, content}` → `{ok: true}`. Paths and content are strings, stage IDs are full OID strings, and version is an opaque string. Successful actions return HTTP 200 in the existing `{success, data}` envelope; errors use the existing error envelope and the codes below. Use POST `/git`; leave `GET_GIT_ACTIONS` unchanged (`packages/kollabor-engine/src/kollabor_engine/routes/code.py:227`).

Add daemon actions `conflicts`, `conflict_content`, `save_conflict_result` and `resolve_conflict`. Add all four to `ACTIONS` and the first two to `GIT_READ_ACTIONS` (`kollabor/code_service/git.py`). Return workspace-relative paths, full hex stage IDs and bounded base/ours/theirs content, plus a content-hash file version. Save checks expected stage IDs and version and writes through the guarded `files._checked_write` (`kollabor/code_service/files.py:460`); it never stages. Extend the guarded writer for descriptor-relative access: open each parent from the workspace root with `O_NOFOLLOW | O_DIRECTORY`, create the temporary file and replace using directory descriptors, and recheck the final path. Save and Resolve hold the repository lock from the stage check through file replacement. The lock is an OS file lock on `<git-common-dir>/kollab-write.lock` through `kollabor_config.file_lock.locked_file`, built by the plugin spec daemon lane. Every Git write and editor save in the repository takes it, across sessions and daemons. Hold `files._WRITE_LOCK` for the final version check and replacement. Resolve also holds it through the index update. Use a consistent lock order with editor saves, without recursively taking the non-reentrant file lock. Resolve hashes the confirmed result with `git hash-object -w --stdin`, stages that blob using `git update-index --cacheinfo <mode>,<blob>,<path>`, then writes the working file. Never stage by rereading the working file. If replacement fails after the index update, report the partial outcome and refresh the index and file; never claim success or retry automatically. Apply the outside-workspace policy to every NUL-delimited path before returning content or writing. Refuse stale and outside-workspace paths; guard against symlink swaps at open and route index modes 120000 and 160000 to external resolution. All writes obey both existing read-only gates (`kollabor/code_service/__init__.py:59`) and outside-workspace policy (`kollabor/code_service/settings.py:77`). No shell interpolation. Three-way editor host callback must preserve unsaved buffers and owner/epoch checks (`packages/kollabor-webui/frontend/src/components/code/open-file.ts:110`).

The marker rule is deliberately stricter than the reference check (`apps/server/src/vcs/GitVcsDriverCore.ts:4235`): a lone separator counts. Treat lines beginning with seven or more `<`, `=`, `>` or `|` conflict marker characters as unresolved; refuse Mark Resolved until removed and no hunk remains unresolved. Verified means the staged blob equals the confirmed saved bytes. Existing Stage and Stage All must refuse unmerged paths so they cannot bypass this gate. Warn before discarding dirty text on Cancel, file switch or Take actions; explain that aborting the Git operation outside Kollab discards saved results. Show unmerged rows in Changes with a textual Conflict badge and open the resolver on activation.

Marcode detects unresolved files before commit (Marcode `apps/server/src/vcs/GitVcsDriverCore.ts:4245`); port the explicit unresolved-file guard, drop its commit-specific wording. No three-way resolver was established in the inspected reference.

An older daemon returns 400 `unknown_action` (`kollabor/code_service/git.py:428`); hide the affected feature control and show “Restart this agent to use Conflict Resolver.” Do not retry it. Each new action raises `GitRequestError(status, code, message)`; reuse `git_failed`, `unknown_action`, `read_only`, `git_read_only` and `path_outside_workspace` where applicable. Reads use the 30-second `GIT_TIMEOUT` (`kollabor/code_service/git.py:29`).

New error codes: `conflict_stale` (409), `conflict_unsupported` (400), and `conflict_markers` (409).

## Configuration
Reuse global `plugins.git.enabled`, default true, changed in Settings > Plugins; #1673 must implement and verify this built-in switch. Existing daemon policy settings remain authoritative (`kollabor/code_service/settings.py:77`). Limits and action semantics are fixed in code for predictable safety. N/A: no new project setting, environment variable or `/config` command.

## Packaging
Bundled Git plugin, enabled by default and disabled in Settings > Plugins, with its entry at today's Git position (Owner, 2026-12-20). #1673 must deliver: bundled lifecycle, editor-hosted contribution, selected workspace and session identity, scoped session-code bridge with remote transport, visibility and retention; editor operations are required where content opens or changes. Do not validate remote paths on the engine. Panel UI belongs in `bundles/plugins/git/web/`, with entry `bundles/plugins/git/web/src/index.tsx`; Git actions belong in the core daemon `ACTIONS` table (`kollabor/code_service/git.py:407`). The scoped session-code bridge allows exactly the names in `ACTIONS` and `GIT_READ_ACTIONS` in `kollabor/code_service/git.py` for the `git` operation, plus the existing file-tree status read. It never permits direct file-write operations or terminal access. Feature actions are added only to those tables. Named Git actions may themselves write files. The first-party plugin runs in the page: this scope prevents mistakes, not malicious plugin code; third-party sandboxing is out of scope.

## Security and privacy
Authorize the session and selected workspace at the daemon, preserve read-only and outside-workspace restrictions, and validate all untrusted paths and refs. The remote session runs Git on its own computer. No secrets are intentionally collected. Git push, if invoked, contacts the configured remote using existing credentials; a relay can see transport metadata and any content not protected by the existing transport. Render Git-derived strings and content as text, never raw HTML. Git and hook output can contain secrets. Show it only in this session’s panel and never log request or response bodies, except that the confirmed review diff enters the chat transcript as described in spec 20. Do not promise redaction.

On timeout, stop the Git process with SIGTERM, then SIGKILL after 2 seconds. Never delete `.git/index.lock`. If a later write fails on that lock, show “Git left a lock file. Remove .git/index.lock if no other Git command is running.” Refresh after an uncertain write and never retry it automatically.

## Scenarios
If a text conflict has all stages and the result is saved, then Mark Resolved stages that file. If stages changed or the result is unsaved, then no staging occurs. If one stage is missing and an unsupported delete conflict exists, then show the external-resolution message.

## Failure modes
1. Changed index or worktree: reject stale result.
2. Missing stage: offer external resolution.
3. Binary or large file: offer external resolution.
4. Read-only: disable writes and show the daemon refusal unchanged.
5. Daemon disconnect: preserve editor buffer and show “Connection lost.”
6. Save error: preserve buffer and show “Could not save result.”

## Decisions
- Owner, 2026-12-20: ship this feature in the default-on bundled Git plugin at the existing entry and allow disabling it in Settings > Plugins; this preserves placement and makes it optional.
- Owner, 2026-12-20: generated commit messages, PR text and branch names use the Utility profile in Settings > Providers > Profiles, never a hardcoded model. Profile resolution reads the configured Utility job and falls back to Default when no Utility use is set (`packages/kollabor-ai/src/kollabor_ai/jobs.py:82`). This feature generates none of those texts.

## Build plan
Paths below are proposed and must be reconciled with the final #1673 plugin layout before implementation. Follow the build order and shared-file serialization in `docs/specs/git-plugin.md`; each lane owns only its named files. Step 0: mockup approved by the owner before any code.
1. Plugin backend: `kollabor/code_service/git.py`, `kollabor/code_service/__init__.py`, `kollabor/code_service/files.py`; waits for the #1673 session-code bridge, implements bounded stage reads and guarded writes.
3. Plugin UI: `bundles/plugins/git/web/src/conflicts.tsx` and `bundles/plugins/git/web/src/git-panel.tsx`; waits for lanes 1 and 2 and the three-way editor host callback.
2. Host: `packages/kollabor-webui/frontend/src/plugins/sdk.ts`, `packages/kollabor-webui/frontend/src/plugins/surfaces.tsx`, `packages/kollabor-webui/frontend/src/components/code/CodeEditorView.tsx`; waits for #1673 editor slot and exposes fenced three-way editing.
4. Documentation: `docs/features/code-shell.md`, `docs/reference/agent-guide/components.md`, `changes/<N>.added.md`; waits for behavior and owns only these files. Read `bundles/skills/kollab-development/SKILL.md` before implementation.

## Test plan
Provide a Retry button for recoverable read failures; never automatically retry an uncertain write. Test the restart message and focus restoration.
Write red-first `tests/unit/test_issue_<N>_conflict_resolver.py` for daemon behavior and `packages/kollabor-webui/frontend/tests/conflict-resolver-<N>.test.tsx` for UI, access, errors and stale state. Add host/transport tests in separately named files if those contracts change. Run each new or changed Python test file in a required CI suite 20 times. Test concurrent editor saves, symlink swaps, outside paths, stale stages and index-update/replace failures. Test that Tab inserts text by default and that Tab and Shift+Tab leave Result when Ctrl+M enables tab focus. Exercise real temporary Git repositories, two sessions and selected folders, disabled plugin, read-only and remote-daemon boundaries. Live proof on desktop at 1280, 820 and 390 px; phone proof is blocked until phone plugin loading exists. Sweep editor, Git panel, chat and remote session for regressions. Create and run a JSON tmux verification spec under `tests/tmux/specs/` (`CLAUDE.md:258`).

## Measuring success
In a manual test repository, all supported conflict choices save and stage the intended bytes in 100% of cases on desktop; measure with `git show :path` and working-tree comparison.

## Docs, site and changelog
Update `docs/features/code-shell.md` and `docs/reference/agent-guide/components.md` if the host contract changes; add `changes/<N>.added.md`. Add concise in-app help for the new action. README, CLAUDE.md, Learn, What's New, site landing page, site docs, screenshots and demo video: N/A unless the implemented surface changes their existing claims.

## Open questions
None.
