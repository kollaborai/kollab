# feat(webui): stage and unstage hunks and lines

Issue: parent #3068 (own issue filed after review)  
Status: Draft  
Owner: Web UI  
Priority score: 4 | Blocks go-live: no

## Problem
The panel stages complete files (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:333`), and the daemon can return a staged or unstaged diff (`kollabor/code_service/git.py:313`). Usage is unmeasured. Assumption: a person sometimes needs only part of a file in a commit.

Marcode renders Git diff hunks and partial hunk offsets (Marcode `apps/web/src/components/DiffPanel.tsx:665`); use that display behavior as a reference, while dropping its thread-specific selection and rendering dependencies. This does not establish that Marcode supports partial staging.

## Goal and non-goals
Stage or unstage selected text hunks and lines while preserving all other index and working-tree content. Binary files, submodules, conflicts, renames, mode changes and partial untracked files are out of scope initially.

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
Open a changed file and choose its staged or unstaged diff. Select a hunk or one or more changed lines and choose **Stage Hunk**, **Stage Lines**, **Unstage Hunk**, or **Unstage Lines**. Touch selects whole hunks only; line selection uses pointer or keyboard. The plugin refreshes both sides on success; unsupported selections explain why.

Desktop request budget: One diff request after selecting a file; one mutation per selection; response includes status. Largest new diff response 256 KiB; reject larger diffs with the unsupported message. These are proposed caps, not measurements. Today status polls every 5 seconds while active (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:19`). Spec 19 replaces this with one `status_wait` long-poll at a time, held up to 25 seconds, at most three idle requests per minute, stopped when hidden. Stash has separate polling (`packages/kollabor-webui/frontend/src/components/code/git/stash-selector.tsx:869`). The native phone app does not load plugin code today (`packages/kollabor-webui/frontend/src/plugins/loader.ts:888`): native phone budget is 0 and this feature is unavailable there until plugin support exists; measure the PhoneLink browser separately.

Every row action is an always-rendered real button, reachable by Tab, with an accessible name including the item. This fixes hover-only and mouse-only behavior during the plugin move. Disabled actions remain focusable with `aria-disabled` and a visible, referenced reason. Use full-opacity `--foreground` for focus, never `ring-ring/50`; focus indicators meet 3:1 contrast and status text 4.5:1 in both themes. Dialog and 390 px overlay touch targets are at least 44 × 44 CSS pixels; in a 180–280 px sidebar controls are at least 24 × 24 px, with truncated paths available in a tooltip. Changed-file rows are real buttons; Enter opens the diff. Place row actions beside, never inside, that button (#1673).

## Surfaces
- Web UI: at 1280 and 820 px use the existing Git sidebar and editor; below 640 px use the toggle-opened sidebar overlay, up to 280 px wide, over the editor (`packages/kollabor-webui/frontend/src/components/code/floating-sidebar.tsx:79`); it offers the same Git actions and editor access. Native phone: unavailable under the current plugin loader; measure the PhoneLink browser separately.
- TUI: N/A: no terminal UI changes.
- CLI, slash commands, pipe: N/A: no interface changes.
- Desktop app: same web UI when plugin loading is available; iOS and Android wrappers: unavailable until their plugin loader supports it.
- Agents and hub: N/A: no new agent tool, prompt or skill; remote sessions execute on their owning daemon.
- Engine routes and hook events: use the existing session code route; no new hook event is required. Existing forwarding is in `packages/kollabor-engine/src/kollabor_engine/routes/code.py:227`.

## What people see
Placement: **Stage Hunk** and **Unstage Hunk**: diff hunk header; apply the selected hunk. The plugin component `git-partial-stage.tsx` mounts in the selected diff view and renders server-returned hunk and line IDs. Each changed line has a checkbox named with its line number and file; Space toggles it, Shift+Arrow extends a range, and checked state and visible text expose selection. Touch selects whole hunks.

Loading: “Loading diff…”. Empty: “No changes to show.” Error: “Could not update the selection. Refresh the diff and try again.” Stale: “The diff changed. Select the changes again.” Unsupported: “Partial staging is not available for this change.” Dirty buffer: “Save or close <file> first.” Binary: “Partial staging is not available for binary files.” Conflicted: “Resolve conflicts before staging parts of this file.” Timeout: “Git timed out; the change may have happened. Refresh to check before retrying.” Lost response or cancellation: “Outcome unknown. Refresh to check before trying again.”

## Contract
The partial staging unsaved-buffer gate is UI-only. Plugin lane 2 adds `dirtyPathsUnder(root)`, which reads this page’s editor store. Disable the button for a dirty file and show “Save or close <file> first.” Other browser windows are not seen.

`partial_diff` takes `{path, side}` (`side` is `staged` or `unstaged`) and returns bounded structured hunks, line IDs, and an opaque snapshot token tied to index and worktree content. `partial_apply` takes `{path, side, token, hunkId, lineIds}`; server regenerates and validates the exact selection, constructs a safe patch itself, checks it against a temporary index (`GIT_INDEX_FILE`). The token fingerprints index and worktree bytes. Extend `_run_git` (`kollabor/code_service/git.py:65`) to allow only a daemon-supplied `GIT_INDEX_FILE` override. Under the common-directory repository lock from #1673, create the real index lock exclusively, re-read and compare both real index and worktree bytes, write the prepared index to that owned lock and rename it over the index. On mismatch or failure remove only the lock this operation created; never remove a pre-existing lock. Leave the real index unchanged on failure before rename. Never accept arbitrary client patches. Preserve context and line endings; reject stale state and cases that cannot be applied safely. Return `{ok, status}`.

The repository lock is an OS file lock on `<git-common-dir>/kollab-write.lock` through `kollabor_config.file_lock.locked_file`. Every Git write and every editor save inside the repository takes it, across sessions and daemons. The plugin spec daemon lane builds it once.

The panel UI lives in the bundled Git plugin (`bundles/plugins/git/web/`, see `docs/specs/git-plugin.md`). The Git operations are new actions in the core daemon service `kollabor/code_service/git.py` (its `ACTIONS` table at `kollabor/code_service/git.py:407`), reached through the plugin's scoped session-code bridge from #1673; that spec keeps daemon Git in core and allows no engine-local Git process. Existing `/api/git` aliases session requests and carries the selected `codeRoot` (`packages/kollabor-webui/frontend/src/lib/code-fetch.ts:44`); daemon validates it and applies read-only gates (`kollabor/code_service/__init__.py:51`, `kollabor/code_service/__init__.py:109`). Register `partial_diff` in `GIT_READ_ACTIONS` in `kollabor/code_service/git.py` and add this spec’s writes to `ACTIONS` there; use POST for new actions and leave the engine GET allowlist unchanged; preserve literal path and workspace checks. The bridge allows exactly the names in `ACTIONS` and `GIT_READ_ACTIONS` in `kollabor/code_service/git.py`, plus the existing file-tree status read; it cannot call the file-write or terminal operations. Allowed Git mutations can write repository files. The bundled plugin is first-party code in the web page; this scope prevents mistakes, not malicious plugin code. Third-party sandboxing is out of scope. On `400 unknown_action` for a new action, hide that feature’s control and show “Restart this agent to use <Feature>.” Do not add a capability handshake. All proposed contracts are new, not existing APIs.

Render Git text and hook output as plain text, never HTML or Markdown; do not construct links from Git strings. Use one polite status region for loading and success and one alert region for failures. Reads use the existing 30-second timeout (`kollabor/code_service/git.py:29`). New actions raise `GitRequestError(status, code, message)` (`kollabor/code_service/git.py:46`). Reuse `unknown_action` 400, `read_only` and `git_read_only` 403, `path_outside_workspace` 403, `git_failed` 409 or 502 as appropriate, `git_output_too_large` 413 and `git_timeout` 504. New codes: `invalid_input` 400, `stale` 409 and `unsupported` 422. On timeout send SIGTERM to the Git process group, then SIGKILL after 2 seconds; never delete `.git/index.lock`. If a later write hits the lock, show “Git left a lock file. Remove .git/index.lock if no other Git command is running.” On timeout, cancellation, lost response, `git_output_too_large` 413 or `git_output_incomplete` 502 from a write, show “Outcome unknown. Refresh to check before trying again.” Refresh status and never retry automatically. Cancellation is client-side; daemon processes can continue until their timeout, including across a daemon restart. Git and hook output stays in this session’s panel, is never logged, and reaches a model only after confirmation in spec 20; do not promise redaction.

## Configuration
No new feature setting. The bundled plugin uses `plugins.git.enabled`, default true, saved globally through Settings > Plugins; #1673 must implement its packaged web lifecycle (`packages/kollabor-plugins/src/kollabor_plugins/settings.py:234`, `docs/specs/git-plugin.md:68`). Existing daemon `read_only`, `git.read_only`, and `git.allow_outside_workspace` policies apply (`kollabor/code_service/settings.py:28`, `kollabor/code_service/settings.py:46`). Bounds and confirmation behavior stay fixed in code for predictable behavior. Generated text is out of scope; any future generated text uses Settings > Providers > Profiles > Utility, resolved through `packages/kollabor-ai/src/kollabor_ai/jobs.py:82`, never a hardcoded model.

## Packaging
Bundled Git plugin, default on, disabled via Settings > Plugins, with its entry at today’s Git location: Owner, 2026-12-20. This feature depends on the plugin lifecycle, editor host and session-code bridge in #1673. See `docs/specs/git-plugin.md:72`. #1673 is a prerequisite. Shared daemon and editor facilities remain core; feature behavior belongs to the plugin.

## Security and privacy
Requests cross the authenticated web-to-engine-to-session-daemon boundary. Validate session ownership, selected folder and every path on the owning daemon. `call()` currently resolves the selected folder (`kollabor/code_service/__init__.py:109`); add the applicable outside-workspace policy check before using it. Apply existing read-only and outside-workspace gates; use argument arrays and never execute client-supplied shell. Git data may contain sensitive filenames, author names and source text; do not log payloads; only spec 20 may send Git output to a model after the person confirms. Relay traffic carries the existing session transport; do not assume its encryption or visibility properties without verifying that transport.

## Scenarios
- If a hunk contains several edits and one line is selected, then only that line enters the index.
- If a staged line is selected and unstaged, then it leaves the index while the working tree stays unchanged.
- If the file or index changed since display and the action is submitted, then reject the selection.
- If a file is binary or conflicted, then partial controls stay disabled.

## Failure modes
1. Stale token: reject and reload.
2. Invalid line or forged path: reject without mutation.
3. Read-only policy: refuse.
4. Patch cannot apply or index is locked: preserve index and report failure.
5. Unsupported binary, rename or mode change: explain and offer file-level staging.
6. Unknown write outcome: inspect status before retry.

## Decisions
- Owner, 2026-12-20: package in the bundled Git plugin, enabled by default in the existing location, so the feature follows the panel.
- Owner, 2026-12-20: generated text uses the Utility profile; this spec does not generate text.
- Spec proposal: fail closed on stale or unsupported state to protect repository data. Existing #3066 covers commit-view colors and #3067 covers the unsaved indicator; neither is re-specified here.

## Build plan
Plugin lane 2 supplies `dirtyPathsUnder(root)` before the UI lane; disable partial staging for a dirty buffer.
Step 0: mockup approved by the owner before any code.
1. #1673 must deliver: plugin lifecycle, editor host callbacks, session-code bridge and the Git panel move. Follow the build order in `docs/specs/git-plugin.md`: #3065, #1673, then features by priority; one lane at a time owns `git.py` and each starts from the merged previous lane. Wait for its contracts; no file scope is claimed here.
2. Backend lane owns `kollabor/code_service/__init__.py`, `kollabor/code_service/git.py` and `tests/unit/test_issue_<N>_stage_hunks_and_lines.py`: implement the bounded operation and red-first service tests. Wait for lane 1.
3. UI lane owns `bundles/plugins/git/web/src/git-partial-stage.tsx` and `packages/kollabor-webui/frontend/tests/stage-hunks-and-lines-<N>.test.tsx`: implement controls, state, accessibility and red-first tests. Wait for lane 1; coordinate the contract with lane 2. These two lanes share no files.
4. Integration lane owns `bundles/plugins/git/web/src/index.tsx`, `bundles/plugins/git/kollab-plugin.json`, `docs/features/code-shell.md`, and `changes/<N>.added.md`: wire contributions and docs after lanes 2 and 3. The entry follows the shared plugin contract. Serialize shared backend and integration files across feature lanes; file the feature issue before work starts. Implementation handoff must include `bundles/skills/kollab-development/SKILL.md`.

## Test plan
Verify the mockup and screenshots at desktop, 820 px and 390 px through independent visual review. Write red-first tests in `tests/unit/test_issue_<N>_stage_hunks_and_lines.py` and `packages/kollabor-webui/frontend/tests/stage-hunks-and-lines-<N>.test.tsx`; cover mixed lines, reverse selection, unchanged working tree, CRLF, stale token, hostile input, binary and read-only. Run the changed Python test file 20 times for the required gate. Verify desktop at all three widths, keyboard and screen reader, local and remote daemons, disable/re-enable, workspace switching and existing Git flows. Live proof on desktop; on phone confirm plugin absence, then repeat full interaction only once phone plugin support exists. Include an XSS-subject fixture and verify plain-text rendering. An independent reviewer checks the exact final head; an independent visual reviewer checks screenshots at all three widths. Tmux spec: N/A: TUI is not touched.

## Measuring success
In a fixture repository, target 100% correct results across 20 repeated representative operations on desktop, with zero unintended file or index changes. Record results manually; no telemetry is collected (#421).

## Docs, site and changelog
- Repository: update `docs/features/code-shell.md`; README, `docs/reference/agent-guide/`, and CLAUDE.md only if their current contracts change.
- In app: update contextual help and Learn topic if one covers Git; What's New links to the changelog.
- kollabor.ai: update docs and screenshots when the feature ships; landing page and demo video are N/A unless they show this workflow.
- Add `changes/<N>.added.md`; only release work edits the consolidated changelog.

## Open questions
None.
