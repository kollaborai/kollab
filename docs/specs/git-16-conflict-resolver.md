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

The current panel polls status every five seconds while active (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:304`); status is scoped to the selected workspace (`kollabor/code_service/git.py:241`). The phone app does not load plugin code today (`packages/kollabor-webui/frontend/src/plugins/loader.ts:888`); it cannot use this feature until phone plugin hosting exists.
Desktop: 1 status request before the list; opening a file adds 1 sequential content request; save and mark each add 1. Cap each content response at 1024 KiB; oversized files are unsupported. Existing status polls every 5 seconds while active, stops hidden; stash polling remains separate.
Keyboard: all actions, menus and dialogs are reachable and operable with Tab, Enter and Escape; restore focus on close. Provide descriptive accessible names and announce loading, errors and updates. Controls target at least 44 x 44 CSS pixels on touch.

## Surfaces
- Web UI: at 1280 and 820 px keep the existing editor sidebar; at 390 px stack or scroll without clipping. Phone over PhoneLink: unavailable until plugin code can load; do not present a nonfunctional action.
- TUI: N/A: no command, widget or modal changes.
- CLI, slash commands and pipe mode: N/A: unchanged.
- Desktop app and iOS / Android wrappers: desktop uses the web plugin; mobile wrappers inherit the phone plugin limitation.
- Agents and hub: N/A: no new agent tool, prompt, skill or hub message; a remote session uses its own daemon.
- Engine routes and hooks: use the authenticated session bridge; no new public hook event is required. Plugin lifecycle and stream events, if any, remain scoped to the plugin.

## What people see
Loading: “Loading Conflicts…”; empty: “No conflicts.”; failure: “Could not load conflicts.” Buttons: “Take Ours”, “Take Theirs”, “Take Both”, “Save Result”, “Mark Resolved”, “Cancel”. Confirmation: “Stage this resolved file?” For binary, missing stage, rename/delete or unsupported encoding: “Resolve this conflict outside Kollab.”

## Contract
Add daemon actions `conflicts`, `conflict_content` and `resolve_conflict`; return workspace-relative paths, stage object IDs and bounded base/ours/theirs content, plus a result version. Save and stage accept the path and expected stage IDs and file version; reject stale or outside-workspace paths. Do not follow escaping symlinks. All writes obey both existing read-only gates (`kollabor/code_service/__init__.py:59`) and outside-workspace policy (`kollabor/code_service/settings.py:77`). No shell interpolation. Three-way editor host callback must preserve unsaved buffers and owner/epoch checks (`packages/kollabor-webui/frontend/src/components/code/open-file.ts:110`).

Marcode detects unresolved files before commit (Marcode `apps/server/src/vcs/GitVcsDriverCore.ts:4245`); port the explicit unresolved-file guard, drop its commit-specific wording. No three-way resolver was established in the inspected reference.

## Configuration
Reuse global `plugins.git.enabled`, default true, changed in Settings > Plugins; #1673 must implement and verify this built-in switch. Existing daemon policy settings remain authoritative (`kollabor/code_service/settings.py:77`). Limits and action semantics are fixed in code for predictable safety. N/A: no new project setting, environment variable or `/config` command.

## Packaging
Bundled Git plugin, enabled by default and disabled in Settings > Plugins, with its entry at today's Git position (Owner, 2026-12-20). Depends on PLUGIN-GAPS.md gaps 1 (bundled lifecycle), 2 (editor-hosted contribution), 3 (selected workspace and identity), 5 (the #1673 session-code bridge and remote transport), 7 (visibility) and 8 (retention); gap 4 (editor operations) applies where this feature opens or edits editor content. Gap 6 applies only if an engine-local folder route is added; do not validate remote paths on the engine. All new feature code belongs in the plugin; shared host capabilities belong in core.

## Security and privacy
Authorize the session and selected workspace at the daemon, preserve read-only and outside-workspace restrictions, and validate all untrusted paths and refs. The remote session runs Git on its own computer. No secrets are intentionally collected. Git push, if invoked, contacts the configured remote using existing credentials; a relay can see transport metadata and any content not protected by the existing transport. Do not log file contents, diffs or credentials.

## Scenarios
If a text conflict has all stages and the result is saved, then Mark Resolved stages that file. If stages changed or the result is unsaved, then no staging occurs. If one stage is missing and an unsupported delete conflict exists, then show the external-resolution message.

## Failure modes
1. Changed index or worktree: reject stale result.
2. Missing stage: offer external resolution.
3. Binary or large file: offer external resolution.
4. Read-only: disable writes and show “Git is read only.”
5. Daemon disconnect: preserve editor buffer and show “Connection lost.”
6. Save error: preserve buffer and show “Could not save result.”

## Decisions
- Owner, 2026-12-20: ship this feature in the default-on bundled Git plugin at the existing entry and allow disabling it in Settings > Plugins; this preserves placement and makes it optional.
- Owner, 2026-12-20: generated commit messages, PR text and branch names use the Utility profile in Settings > Providers > Profiles, never a hardcoded model. Profile resolution reads the configured Utility job and falls back to Default when no Utility use is set (`packages/kollabor-ai/src/kollabor_ai/jobs.py:82`). This feature generates none of those texts.

## Build plan
Paths below are proposed and must be reconciled with the final #1673 plugin layout before implementation; lanes own only the named files and wait where stated.
1. Plugin backend: `kollabor/code_service/git.py`; waits for the #1673 session-code bridge, implements bounded stage reads and guarded writes.
2. Plugin UI: `bundles/plugins/git/web/src/conflicts.tsx` and `bundles/plugins/git/web/src/git-panel.tsx`; waits for lane 1 and a three-way editor host callback.
3. Host: `packages/kollabor-webui/frontend/src/plugins/sdk.ts`, `packages/kollabor-webui/frontend/src/plugins/surfaces.tsx`, `packages/kollabor-webui/frontend/src/components/code/CodeEditorView.tsx`; waits for #1673 editor slot and exposes fenced three-way editing.
4. Documentation: `docs/features/code-shell.md`, `changes/<N>.added.md`; waits for behavior and owns only these files. Read `bundles/skills/kollab-development/SKILL.md` before implementation.

## Test plan
Write red-first `tests/unit/test_issue_<N>_conflict_resolver.py` for daemon behavior and `packages/kollabor-webui/frontend/tests/conflict-resolver-<N>.test.tsx` for UI, access, errors and stale state. Add host/transport tests in separately named files if those contracts change. Run each new or changed Python test file in a required CI suite 20 times. Exercise real temporary Git repositories, two sessions and selected folders, disabled plugin, read-only and remote-daemon boundaries. Live proof on desktop at 1280, 820 and 390 px; phone proof is blocked until phone plugin loading exists. Sweep editor, Git panel, chat and remote session for regressions. N/A: tmux spec, because the TUI is not touched.

## Measuring success
In a manual test repository, all supported conflict choices save and stage the intended bytes in 100% of cases on desktop; measure with `git show :path` and working-tree comparison.

## Docs, site and changelog
Update `docs/features/code-shell.md` and `docs/reference/agent-guide/components.md` if the host contract changes; add `changes/<N>.added.md`. Add concise in-app help for the new action. README, CLAUDE.md, Learn, What's New, site landing page, site docs, screenshots and demo video: N/A unless the implemented surface changes their existing claims.

## Open questions
None.
