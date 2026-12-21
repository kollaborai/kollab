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
Open Log, open a row menu, select Revert Commit or Cherry-Pick Commit, review the full commit ID and branch, and confirm. Require a clean index and working tree, no operation in progress, and a non-merge commit. On conflict, retain Git’s operation state and direct the person to resolve or abort outside the panel; refresh status and log after completion.

The current panel polls status every five seconds while active (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:304`); status is scoped to the selected workspace (`kollabor/code_service/git.py:241`). The phone app does not load plugin code today (`packages/kollabor-webui/frontend/src/plugins/loader.ts:888`); it cannot use this feature until phone plugin hosting exists.
Desktop: status and Log requests may run in parallel, 1 sequential confirmation action and 1 log refresh after success. Limit responses to 256 KiB; reject larger results. Status polls every 5 seconds while visible and idle; stash polling remains separate.
Keyboard: all actions, menus and dialogs are reachable and operable with Tab, Enter and Escape; restore focus on close. Provide descriptive accessible names and announce loading, errors and updates. Controls target at least 44 x 44 CSS pixels on touch.

## Surfaces
- Web UI: at 1280 and 820 px keep the existing editor sidebar; at 390 px stack or scroll without clipping. Phone over PhoneLink: unavailable until plugin code can load; do not present a nonfunctional action.
- TUI: N/A: no command, widget or modal changes.
- CLI, slash commands and pipe mode: N/A: unchanged.
- Desktop app and iOS / Android wrappers: desktop uses the web plugin; mobile wrappers inherit the phone plugin limitation.
- Agents and hub: N/A: no new agent tool, prompt, skill or hub message; a remote session uses its own daemon.
- Engine routes and hooks: use the authenticated session bridge; no new public hook event is required. Plugin lifecycle and stream events, if any, remain scoped to the plugin.

## What people see
Loading: “Loading Commits…”; empty: “No commits.” Menu: “Revert Commit”, “Cherry-Pick Commit”. Confirmation: “Apply this commit to the current branch?” or “Revert this commit on the current branch?” Buttons: “Confirm”, “Cancel”. Failure: “Could not apply commit.” Conflict: “Conflicts need resolution. Resolve or abort the operation.”

## Contract
Add `revert_commit` and `cherry_pick_commit` daemon actions with a full verified commit object ID and expected HEAD. Reject merge commits, dirty state, active sequencers, outside-workspace effects and read-only policies; run Git with argument arrays, no shell and no automatic push. Serialize per repository, recheck under the lock; return operation outcome and refreshed status. Preserve conflict state instead of resetting.

Marcode detects cherry-pick/revert sequencer state (Marcode `apps/server/src/vcs/GitVcsDriverCore.ts:4084`) and blocks unsuitable commits (Marcode `apps/server/src/vcs/GitVcsDriverCore.ts:4245`); port those state checks, drop its selected-file commit workflow. No matching row action was established in the inspected reference.

## Configuration
Reuse global `plugins.git.enabled`, default true, changed in Settings > Plugins; #1673 must implement and verify this built-in switch. Existing daemon policy settings remain authoritative (`kollabor/code_service/settings.py:77`). Limits and action semantics are fixed in code for predictable safety. N/A: no new project setting, environment variable or `/config` command.

## Packaging
Bundled Git plugin, enabled by default and disabled in Settings > Plugins, with its entry at today's Git position (Owner, 2026-12-20). Depends on PLUGIN-GAPS.md gaps 1 (bundled lifecycle), 2 (editor-hosted contribution), 3 (selected workspace and identity), 5 (the #1673 session-code bridge and remote transport), 7 (visibility) and 8 (retention); gap 4 (editor operations) applies where this feature opens or edits editor content. Gap 6 applies only if an engine-local folder route is added; do not validate remote paths on the engine. All new feature code belongs in the plugin; shared host capabilities belong in core.

## Security and privacy
Authorize the session and selected workspace at the daemon, preserve read-only and outside-workspace restrictions, and validate all untrusted paths and refs. The remote session runs Git on its own computer. No secrets are intentionally collected. Git push, if invoked, contacts the configured remote using existing credentials; a relay can see transport metadata and any content not protected by the existing transport. Do not log file contents, diffs or credentials.

## Scenarios
If the tree is clean and HEAD still matches, then confirmation starts the requested operation. If the tree is dirty or HEAD moved, then no operation starts. If Git reports a conflict, then leave its state intact and show instructions.

## Failure modes
1. Dirty tree: “Working tree must be clean.”
2. Changed HEAD: “Branch changed. Try again.”
3. Merge commit: “Merge commits are not supported.”
4. Read-only: “Git is read only.”
5. Hook failure: “Could not apply commit.”
6. Conflict: preserve sequencer and show conflict message.
7. Disconnect: refresh before any retry, never retry the mutation automatically.

## Decisions
- Owner, 2026-12-20: ship this feature in the default-on bundled Git plugin at the existing entry and allow disabling it in Settings > Plugins; this preserves placement and makes it optional.
- Owner, 2026-12-20: generated commit messages, PR text and branch names use the Utility profile in Settings > Providers > Profiles, never a hardcoded model. Profile resolution reads the configured Utility job and falls back to Default when no Utility use is set (`packages/kollabor-ai/src/kollabor_ai/jobs.py:82`). This feature generates none of those texts.

## Build plan
Paths below are proposed and must be reconciled with the final #1673 plugin layout before implementation; lanes own only the named files and wait where stated.
1. Plugin backend: `kollabor/code_service/git.py`, `kollabor/code_service/git.py`; waits for the #1673 session-code bridge and implements safe Git mutations.
2. Plugin UI: `bundles/plugins/git/web/src/log-actions.tsx`, `bundles/plugins/git/web/src/git-panel.tsx`; waits for lane 1 and adds confirmation and refresh.
4. Documentation: `docs/features/code-shell.md`, `changes/<N>.added.md`; waits for behavior and owns only these files. Read `bundles/skills/kollab-development/SKILL.md` before implementation.

## Test plan
Write red-first `tests/unit/test_issue_<N>_revert_cherry_pick.py` for daemon behavior and `packages/kollabor-webui/frontend/tests/revert-cherry-pick-<N>.test.tsx` for UI, access, errors and stale state. Add host/transport tests in separately named files if those contracts change. Run each new or changed Python test file in a required CI suite 20 times. Exercise real temporary Git repositories, two sessions and selected folders, disabled plugin, read-only and remote-daemon boundaries. Live proof on desktop at 1280, 820 and 390 px; phone proof is blocked until phone plugin loading exists. Sweep editor, Git panel, chat and remote session for regressions. N/A: tmux spec, because the TUI is not touched.

## Measuring success
In a fixture repository, 100% of clean single-parent revert and cherry-pick operations produce the expected commit and 100% of stale or dirty attempts leave it unchanged, measured on desktop.

## Docs, site and changelog
Update `docs/features/code-shell.md` and `docs/reference/agent-guide/components.md` if the host contract changes; add `changes/<N>.added.md`. Add concise in-app help for the new action. README, CLAUDE.md, Learn, What's New, site landing page, site docs, screenshots and demo video: N/A unless the implemented surface changes their existing claims.

## Open questions
None.
