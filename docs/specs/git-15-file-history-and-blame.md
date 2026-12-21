# feat(webui): file history and blame

Issue: parent #3068 (own issue filed after review)  
Status: Draft  
Owner: Web UI  
Priority score: 4 | Blocks go-live: no

## Problem
The editor mounts Monaco (`packages/kollabor-webui/frontend/src/components/code/editor-pane.tsx:318`, `packages/kollabor-webui/frontend/src/components/code/editor-pane.tsx:444`); the Git log and patch opener are repository-wide (`kollabor/code_service/git.py:285`, `packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:390`). Frequency is unmeasured. Assumption: people need to trace a line and earlier file versions.

## Goal and non-goals
Show a selected tracked file’s paged history and line blame in the editor gutter, with commit patch navigation. No edits to old revisions, background analytics, or blame of unsaved content.

## Value and priority
| Factor | Scale | Score | Why |
|---|---|---:|---|
| Value | 1 nice to have, 3 removes a real pain, 5 unlocks something people cannot do today | 4 | Removes a Git workflow limitation. |
| Reach | 1 rare or few people, 3 weekly, 5 every day for most people | 3 | Estimated weekly use by people editing code. |
| Confidence | 1 a guess, 2 some evidence, 3 measured or asked for by people who use it | 2 | Owner requested the capability; usage is unmeasured. |
| Effort | 1 under a day, 2 a few days, 3 a week, 5 several weeks, 8 a month or more | 5 | Requires backend and editor or panel work. |
| Upkeep | 0 none, 1 some ongoing care, 2 needs regular attention or on-call | 1 | Git edge cases need ongoing care. |

Priority score = 4 x 3 x 2 / (5 + 1) = 4.

## User experience
Open a saved tracked file; choose **File History** for commits or **Show Blame** to annotate lines. Select a gutter annotation using keyboard or pointer to see author, date, commit and summary; choose **Open Commit Diff**. **Hide Blame** removes annotations. Unsaved edits hide blame until saved and refreshed.

Desktop request budget: History: one request to open and one per additional page, max 256 KiB each. Blame: one request on explicit enable, max 512 KiB; no per-line requests or polling. Commit click adds one patch request. These are proposed caps, not measurements. Existing status polling is one request every 5 seconds while the panel is active and idle; it stops when hidden (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:19`, `packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:304`). Stash has separate polling (`packages/kollabor-webui/frontend/src/components/code/git/stash-selector.tsx:869`). The phone app does not load plugin code today (the Git plugin spec (`docs/specs/git-plugin.md`):20`): phone budget is 0 and this feature is unavailable there until plugin support exists.

Keyboard operation covers all controls and focus returns after dialogs; screen reader names include file and action, status and errors are announced, and touch targets are at least 44 × 44 CSS pixels.

## Surfaces
- Web UI: at 1280 and 820 px use the existing Git sidebar and editor; at 390 px stack or scroll controls without clipping. Phone over PhoneLink: unavailable under the current plugin loader.
- TUI: N/A: no terminal UI changes.
- CLI, slash commands, pipe: N/A: no interface changes.
- Desktop app: same web UI when plugin loading is available; iOS and Android wrappers: unavailable until their plugin loader supports it.
- Agents and hub: N/A: no new agent tool, prompt or skill; remote sessions execute on their owning daemon.
- Engine routes and hook events: use the existing session code route; no new hook event is required. Existing forwarding is in `packages/kollabor-engine/src/kollabor_engine/routes/code.py:227`.

## What people see
Loading: “Loading File History…” and “Loading Blame…”. Empty: “No history for this file.” Uncommitted line: “Uncommitted Change”. Buttons: **File History**, **Show Blame**, **Hide Blame**, **Load More**, **Open Commit Diff**. Errors: “Could not load file history.” and “Could not load blame.” Dirty: “Save this file to show blame.” Unsupported: “Blame is not available for this file.”

## Contract
`file_history` takes `{path, cursor?}` and returns bounded `{entries, nextCursor, snapshot}`; follow renames only within validated workspace boundaries. `file_blame` takes `{path, contentFingerprint}` and returns `{head, contentFingerprint, lines: [{line, commit, author, date, summary}]}`; identify uncommitted lines explicitly. Snapshot the actual on-disk bytes and verify before and after Git reads; never attach data to a different editor buffer or workspace epoch. Reject binary, oversized, untracked and outside-workspace paths. No source file contents in telemetry.

The panel UI lives in the bundled Git plugin (`bundles/plugins/git/web/`, see `docs/specs/git-plugin.md`). The Git operations are new actions in the core daemon service `kollabor/code_service/git.py` (its `ACTIONS` table), reached through the plugin's scoped session-code bridge from #1673; that spec keeps daemon Git in core and allows no engine-local Git process. Existing `/api/git` aliases session requests and carries the selected `codeRoot` (`packages/kollabor-webui/frontend/src/lib/code-fetch.ts:44`); daemon validates it and applies read-only gates (`kollabor/code_service/__init__.py:51`, `kollabor/code_service/__init__.py:109`). Register read actions in the daemon read allowlist and writes as writes; preserve literal path and workspace checks. All proposed contracts are new, not existing APIs.

## Configuration
No new feature setting. The bundled plugin uses `plugins.git.enabled`, default true, saved globally through Settings > Plugins; #1673 must implement its packaged web lifecycle (`packages/kollabor-plugins/src/kollabor_plugins/settings.py:234`, the Git plugin spec (`docs/specs/git-plugin.md`):25`). Existing daemon `read_only`, `git.read_only`, and `git.allow_outside_workspace` policies apply (`kollabor/code_service/settings.py:28`, `kollabor/code_service/settings.py:46`). Bounds and confirmation behavior stay fixed in code for predictable behavior. Generated text is out of scope; any future generated text uses Settings > Providers > Profiles > Utility, resolved through `packages/kollabor-ai/src/kollabor_ai/jobs.py:82`, never a hardcoded model.

## Packaging
Bundled Git plugin, default on, disabled via Settings > Plugins, with its entry at today’s Git location: Owner, 2026-12-20. This feature depends on plugin gaps 1, 2, 3, 4, 5, 7 and 8; add a declarative gutter decoration and file/buffer lifecycle API beyond gap 4, with cleanup on disable. See the Git plugin spec (`docs/specs/git-plugin.md`):23`. #1673 is a prerequisite. Shared daemon and editor facilities remain core; feature behavior belongs to the plugin.

## Security and privacy
Requests cross the authenticated web-to-engine-to-session-daemon boundary. Validate session ownership, selected folder and every path on the owning daemon. Apply existing read-only and outside-workspace gates; use argument arrays and never execute client-supplied shell. Git data may contain sensitive filenames, author names and source text; do not log payloads or send them to a model or external service. Relay traffic carries the existing session transport; do not assume its encryption or visibility properties without verifying that transport.

## Scenarios
- If a saved tracked file and matching blame snapshot exist, then show line annotations.
- If the editor has unsaved edits or the disk changes, then hide annotations until a fresh matching result exists.
- If a file has earlier commits and Load More is selected, then append its history.
- If a file is untracked or binary, then explain why blame is unavailable.

## Failure modes
- Stale file, buffer or workspace epoch: discard response.
- Binary, untracked, too large or unsupported encoding: explain.
- Outside-workspace path or rename traversal: refuse.
- Missing history or shallow boundary: show available history and boundary.
- Git or daemon failure: keep editor usable and show error.
- Plugin disable or editor close: remove decorations and cancel requests.

## Decisions
- Owner, 2026-12-20: package in the bundled Git plugin, enabled by default in the existing location, so the feature follows the panel.
- Owner, 2026-12-20: generated text uses the Utility profile; this spec does not generate text.
- Spec proposal: fail closed on stale or unsupported state to protect repository data. Existing #3066 covers patch colors, #3067 the unsaved indicator, and #3079 the save icon. Dirty-state checks here consume editor state without changing those bugs.

## Build plan
1. Prerequisite #1673 owns its plugin lifecycle, editor host and daemon bridge. Wait for its contracts; no file scope is claimed here.
2. Backend lane owns `kollabor/code_service/git.py` and `tests/unit/test_issue_<N>_file_history_and_blame.py`: implement the bounded operation and red-first service tests. Wait for lane 1.
3. UI lane owns `bundles/plugins/git/web/src/git-file-history.tsx` and `packages/kollabor-webui/frontend/tests/file-history-and-blame-<N>.test.tsx`: implement controls, state, accessibility and red-first tests. Wait for lane 1; coordinate the contract with lane 2. These two lanes share no files.
4. Integration lane owns `bundles/plugins/git/web/src/index.js`, `bundles/plugins/git/kollab-plugin.json`, `docs/features/code-shell.md`, and `changes/<N>.added.md`: wire contributions and docs after lanes 2 and 3. Proposed paths must be reconciled with #1673 before implementation. Implementation handoff must include `bundles/skills/kollab-development/SKILL.md`.

## Test plan
Write red-first tests in `tests/unit/test_issue_<N>_file_history_and_blame.py` and `packages/kollabor-webui/frontend/tests/file-history-and-blame-<N>.test.tsx`; cover rename history, pagination, blame lines, uncommitted lines, dirty buffers, stale response, path containment, cleanup. Run the changed Python test file 20 times for the required gate. Verify desktop at all three widths, keyboard and screen reader, local and remote daemons, disable/re-enable, workspace switching and existing Git flows. Live proof on desktop; on phone confirm plugin absence, then repeat full interaction only once phone plugin support exists. Tmux spec: N/A: TUI is not touched.

## Measuring success
In a local test repository, target 100% correct results across 20 repeated representative operations on desktop, with zero unintended file or index changes. Record results manually; no usage telemetry is assumed.

## Docs, site and changelog
- Repository: update `docs/features/code-shell.md`; README, `docs/reference/agent-guide/`, and CLAUDE.md only if their current contracts change.
- In app: update contextual help and Learn topic if one covers Git; What's New links to the changelog.
- kollabor.ai: update docs and screenshots when the feature ships; landing page and demo video are N/A unless they show this workflow.
- Add `changes/<N>.added.md`; only release work edits the consolidated changelog.

## Open questions
None.
