# feat(webui): preview stashes before apply, and pop

Issue: parent #3068 (own issue filed after review)  
Status: Draft  
Owner: Web UI  
Priority score: 6.75 | Blocks go-live: no

## Problem
The stash list can apply a stash, while the daemon already exposes a patch by stash index (`kollabor/code_service/git.py:399`, `kollabor/code_service/git.py:702`). A person cannot inspect a stable-identity preview and choose Pop in this flow; need and frequency are assumptions. Stash delete, unknown branch, row layout and tooltips are covered by #3065, #3076, #3077 and #3078.

## Goal and non-goals
Show changed files and diff before Apply and offer Pop. Non-goals: re-specifying stash deletion, branch labeling, row layout or tooltips.

## Value and priority
| Factor | Scale | Score | Why |
|---|---|---:|---|
| Value | 1–5 | 3 | Enables the stated workflow or reduces its friction. |
| Reach | 1–5 | 3 | Estimated frequency among Git users; not measured. |
| Confidence | 1–3 | 3 | The owner asked for this directly on 2026-12-20 after using the panel. |
| Effort | 1–8 | 3 | Estimated implementation and integration effort. |
| Upkeep | 0–2 | 1 | Git and plugin contracts need ongoing care. |

Priority score = 3 x 3 x 3 / (3 + 1) = 6.75. This does not block go-live: it extends an existing workflow.

## User experience
Select Preview on a stash to open a read-only editor tab, inspect changed files and expand diffs, then choose Apply, Pop or Cancel. Apply retains the stash. Pop applies and drops only after a clean apply; on conflict or failed drop retain the stash and report its branch and message. If another stash was dropped by a concurrent writer, restore it; its order may change. Refresh the list after a mutation.

Desktop: one request to load preview after selecting a stash; one mutation request and one list refresh after Apply or Pop. Response ≤512 KiB; report oversized preview. No preview polling; existing visible status and stash polls continue and stop when hidden (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:304`, `packages/kollabor-webui/frontend/src/components/code/git/stash-selector.tsx:869`).

Keyboard: every row action is an always-rendered button, reachable by Tab, with an item-specific aria-label; Enter or Space activates it. During a write, disable Cancel and ignore Escape until the response or timeout. Otherwise Escape closes dialogs and returns focus to the trigger or list heading; after removal focus moves to the next row or heading. Announce errors and partial results as alerts, success and counts as status. Text contrast is at least 4.5:1. Use `text-muted-foreground` for muted text and icons, darker amber for notices, and focus rings and icon edges with at least 3:1 contrast. Use `role="status"` for loading and `role="alert"` for errors. Use `pointer-coarse:min-h-11 pointer-coarse:min-w-11` and 44 x 44 CSS pixel targets for coarse pointers, including existing tabs, Refresh, Stage All and the resize divider; fix hover-only and mouse-only controls as parity work. The divider’s 44 px coarse-pointer hit area sits outside the column edge, never over row actions. Changed-file rows are buttons; Stage and Unstage are always visible with path-specific aria-labels, and status badges have word labels.

The existing Changes, Stashes and Log tabs remain. A header overflow button opens the Git header menu. Put row actions beside, never inside, the item button. The plugin migration owns the overflow mount and branch selector. When opening a file or diff on a narrow screen, hide the overlay as the file tree does (`packages/kollabor-webui/frontend/src/components/code/CodeEditorView.tsx:325`).

Phone over PhoneLink: N/A; the phone does not load plugin code yet.

## Surfaces
Web UI: preserve the sidebar and editor at 1280 and 820 px; at 390 px use the existing 280 px overlay, closed by its title-bar toggle; dialogs fill the available screen. Phone over PhoneLink: unavailable until the phone loads plugin code (`packages/kollabor-webui/frontend/src/plugins/loader.ts:888`); do not claim phone support.

TUI: N/A: no terminal changes. CLI flags, slash commands and pipe mode: N/A. Desktop wrapper: use the same web UI; iOS/Android wrappers: no plugin feature until their host supports it. Agents and hub: no new agent tool or prompt; session daemon operations reach the selected remote computer. Engine and hooks: use the scoped session code bridge; add actions to `kollabor/code_service/git.py`, with no engine-local Git process and no new hook events.

## What people see
Preview; Changed Files; Apply; Pop; Cancel. Loading: "Loading stash preview…" Empty: "No changed files." Errors: "Stash no longer exists.", "Could not load stash preview.", "Could not apply stash.", "Stash applied but kept: <branch> — <message>.", "Resolve conflicts; stash was kept."

For `stash_moved`, show "Stash list changed. Refresh and try again."

## Contract
The shared repository lock is an OS file lock on `<git-common-dir>/kollab-write.lock`, using `kollabor_config.file_lock.locked_file`. Every Git write and editor save inside the repository takes it across sessions and daemons. The plugin spec daemon lane builds it. External Git does not honor it.

Add `show_stash_checked {stashCommit}` with immutable `stashCommit`, resolve membership as in `_named_stash` (`kollabor/code_service/git.py:683`), and return `{stashCommit, files:[{path, status, binary}], diff}` including tracked and untracked stash content with `git stash show --include-untracked`. List paths NUL-delimited with `--no-renames` and enforce the outside-workspace policy (`kollabor/code_service/settings.py:46`, `:77`) for each before returning any content. Reject oversized previews explicitly; do not silently omit untracked files. Require a full 40- or 64-hex object ID and exact membership for show, Apply and Pop. Apply uses the new action `apply_stash_checked {stashCommit}` with the previewed ID, never a position. An older daemon returns `unknown_action` and the panel shows the restart message. The preview response echoes that exact ID; disable Apply and Pop unless it matches the selection, so an older daemon cannot apply an unreviewed stash. Add `pop_stash {stashCommit}`; Pop depends on #3065: under the shared repository lock confirm exact stash membership, apply by commit, and only if apply exits zero and no unmerged paths remain, resolve the commit to `stash@{n}`, drop that position and read the dropped commit from Git output. If it differs from the requested commit, record its full SHA and message, restore it with `git stash store` using that message, and return `stash_moved`; restored order may change. If restore fails, return the dropped SHA and message with recovery instructions. Return `{ok, appliedStashId, applied, dropped, conflicts}` and distinguish drop failure. External Git writers do not honor daemon locks. Add `show_stash_checked` to `GIT_READ_ACTIONS` (`kollabor/code_service/git.py`). Use existing editor callback if opening read-only patch.

No port is assumed for this preview.

Stash writes use a 60-second timeout. Reads retain `GIT_TIMEOUT` (30 seconds; `kollabor/code_service/git.py:29`). Keep the existing 512 KiB per-stream limit (`kollabor/code_service/git.py:30`); return an explicit size error on overflow. Paged actions use opaque `cursor`, `limit` capped at 100, `nextCursor`, and `invalid_cursor` for malformed cursors. On timeout send SIGTERM, then SIGKILL after 2 seconds; return `git_timeout`. Never delete `.git/index.lock`. If a later write fails on it, show "Git left a lock file. Remove .git/index.lock if no other Git command is running." On disconnect or timeout the outcome may be unknown: refresh affected state before any manual retry; never automatically retry a write.

Every new action raises `GitRequestError(status, code, message)` on failure. The existing envelope is `{success:false, error:{code,message}, detail:message}`; success is `{success:true, data}` (`kollabor/code_service/git.py:46`, `:53`, `:420`). Reuse `git_failed`, `git_timeout`, `git_output_too_large`, `path_outside_workspace` and the existing read-only refusal where applicable. A `400 unknown_action` hides that feature’s control and shows "Restart this agent to use <Feature>." There is no capability handshake.

New code: `stash_moved` (409). Reuse `stash_not_found`, `invalid_stash` and `git_failed`. Extend `GitRequestError`, `serve` and `_fail` to pass optional partial-result `data`; the first daemon lane owns this shared envelope. A partial failure adds `data: {appliedStashId, applied, dropped, conflicts}` to the failure envelope. Show "Stash applied.", "Stash applied and removed.", "Stash applied but kept: <branch> — <message>." and "Git is read only for this agent." Identify a retained stash by branch and message. Pop applies the stash and then removes it.

## Configuration
No new setting. New global `plugins.git.enabled`, added by #1673, defaults to true and is changed in Settings > Plugins, subject to #1673 implementing bundled discovery. No new `/config` command or environment variable. Request limits and policy checks are fixed in code to bound resource use and enforce the trust boundary.

## Packaging
Bundled Git plugin (#1673): enabled by default in Settings > Plugins, with its entry at today’s Git location (Owner, 2026-12-20). #1673 must deliver: bundled lifecycle, editor slot, selected workspace and identity, daemon transport, folder boundary, visibility and retention. Git operations remain in the core daemon. The owner chose the plugin so the panel can be disabled.

Generated text, if later added, must use the Utility profile selected in Settings > Providers > Profiles, never a hardcoded model (Owner, 2026-12-20). The existing resolver reads `kollabor.llm.jobs`, resolves Utility and falls back to Default when its primary is empty (`packages/kollabor-ai/src/kollabor_ai/jobs.py:26`, `packages/kollabor-ai/src/kollabor_ai/jobs.py:82`). This feature generates no text.

## Security and privacy
The bundled Git plugin is first-party code in the web UI page; its scoped bridge prevents mistakes, not malicious plugin code. Third-party plugin sandboxing is out of scope. The bridge allows exactly the names in `ACTIONS` and `GIT_READ_ACTIONS` in `kollabor/code_service/git.py`. Add this feature’s actions to those tables only. The bridge also allows the existing file-tree status read; no file writes or terminal access. The browser crosses the authenticated engine-to-session-daemon boundary; validate on the daemon, preserve code enable, read-only and outside-workspace gates (`kollabor/code_service/__init__.py:51`, `kollabor/code_service/settings.py:77`). Use argument arrays, validate refs and paths, do not execute shell text or repository-supplied scripts. The relay can see only transport metadata if the existing encrypted transport provides that guarantee; verify its actual contract before implementation. Git output and diffs may contain secrets. Show them only in this session’s panel; never log them or send them to a model except through confirmed review (spec 20). No redaction is promised. Render repository and remote strings as text, never HTML. Build diff highlighting from text spans, never HTML.

## Scenarios
If Apply succeeds and the stash remains present, then the changes appear and the stash stays. If Pop succeeds cleanly and the same stash is still present, then it is removed; if apply conflicts or identity changes, then it is kept.

## Failure modes
1. Stash disappeared: show stale error.
2. Index shifted: resolve by commit and never apply another entry.
3. Conflict: retain stash and show files.
4. Drop failure after apply: say applied but kept.
5. Binary or oversized content: label or reject without hiding changes.
6. Read-only policy: disable mutation.
7. Daemon disconnect: show uncertain result and refresh before retry.

## Decisions
Owner, 2026-12-20: ship this inside the default-on bundled Git plugin at the existing entry; allow disabling it in Settings > Plugins. Owner, 2026-12-20: any generated text uses the Utility profile, so provider choice remains configurable. Remaining behavior in this draft is proposed for review.

## Build plan
The plugin entry is `bundles/plugins/git/web/src/index.tsx`.
Step 0: mockup approved by the owner before any code.
Follow the shared order in `docs/specs/git-plugin.md`: #3065, #1673, then features by priority score. Only one lane at a time owns `kollabor/code_service/git.py`; each starts from the merged preceding lane. The daemon lane adds its actions to `ACTIONS` and `GIT_READ_ACTIONS` as applicable and owns its read-only gate additions in `kollabor/code_service/__init__.py`.
1. Git-plugin lane 2 host: `packages/kollabor-webui/frontend/src/plugins/sdk.ts`, `packages/kollabor-webui/frontend/src/plugins/surfaces.tsx`, `packages/kollabor-webui/frontend/src/components/code/CodeEditorView.tsx`; delivers transport and editor operations.
2. Daemon: `kollabor/code_service/git.py`, `tests/unit/test_issue_<N>_stash_preview.py`; waits on transport and the preceding Git daemon lane; shared daemon files have one owner at a time.
3. Plugin UI: `bundles/plugins/git/web/src/stash-preview.tsx`, `packages/kollabor-webui/frontend/tests/stash-preview-<N>.test.tsx`; waits on contract and preceding plugin UI lanes that own shared files.
4. Docs: `docs/features/code-shell.md`, `changes/<N>.added.md`; waits on UI.

## Test plan
Test rejection of tracked and untracked paths outside the workspace, stale membership before apply, conflicts with unmerged paths, and failed wrong-entry restoration with its SHA and message.
Red-first: `tests/unit/test_issue_<N>_stash_preview.py` covers untracked and binary content, shifted index, conflict, drop failure, concurrent shifted drop and restoration, and policy; `packages/kollabor-webui/frontend/tests/stash-preview-<N>.test.tsx` covers preview and Apply/Pop outcomes.

Run each new or changed required-suite Python test file 20 times; any non-quarantined failure blocks the PR. Test with isolated repositories and no network. Create and run a feature JSON test in `tests/tmux/specs/` for startup and plugin lifecycle (`CLAUDE.md:258`); browser proof covers the web UI. Live proof: exercise the desktop web UI at 1280, 820 and 390 px, local and remote daemon, with the plugin enabled and disabled; include screenshots and accessibility checks; an independent vision reviewer checks screenshots at 1280, 820 and 390 px, and the UI is held if none is available; phone proof is blocked until plugin loading exists. Sweep retained editor tabs, workspace changes, hidden polling and read-only policy.

## Measuring success
Kollab has no usage telemetry yet (#421), so success is measured on fixtures, not counted in the field. A scripted desktop browser run over fixture stashes (tracked, staged, untracked, binary, oversized): the preview lists every file `git stash show --include-untracked --name-status` lists, Apply keeps the stash, Pop drops exactly that stash only on clean apply, and a conflicting Pop keeps it. Target all fixtures passing, repeated 20 times.

## Docs, site and changelog
Update `docs/features/code-shell.md`, the relevant `docs/reference/agent-guide/` page, and in-app Learn/help. README and CLAUDE.md: update only if their described behavior changes. What's New: add the user-facing change. kollabor.ai landing page, docs, screenshots and demo video: update the Git material if it depicts the changed screen. Add `changes/<N>.added.md`; do not edit the consolidated changelog.

## Open questions
Child issue number and corresponding test and changelog filenames must be assigned before implementation.
