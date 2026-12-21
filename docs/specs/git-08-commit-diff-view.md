# feat(webui): per-file collapsible commit diffs

Issue: parent #3068 (own issue filed after review)  
Status: Draft  
Owner: Web UI  
Priority score: 4.5 | Blocks go-live: no

## Problem
Commit clicks currently open a single read-only virtual patch (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:390`, `kollabor/code_service/git.py:332`). Navigating a long patch may be difficult; frequency and impact are assumptions. Color is separately tracked in #3066; unsaved indicator and tab save icon are #3067 and #3079.

## Goal and non-goals
Let a person expand individual changed files and choose unified or side-by-side diffs with wrapping. Non-goals: editing a commit, staging, changing commit colors or fixing tab indicators.

## Value and priority
| Factor | Scale | Score | Why |
|---|---|---:|---|
| Value | 1–5 | 3 | Enables the stated workflow or reduces its friction. |
| Reach | 1–5 | 3 | Estimated frequency among Git users; not measured. |
| Confidence | 1–3 | 3 | The owner asked for this directly on 2026-12-20 after using the panel. |
| Effort | 1–8 | 5 | Estimated implementation and integration effort. |
| Upkeep | 0–2 | 1 | Git and plugin contracts need ongoing care. |

Priority score = 3 x 3 x 3 / (5 + 1) = 4.5. This does not block go-live: it extends an existing workflow.

## User experience
Open a commit from Log. See its metadata and file list; expand a file to load its diff. Choose Unified or Side By Side and toggle Wrap Lines. Collapse files independently. On narrow screens side-by-side has horizontal scrolling and an accessible Unified option. Label each side and mark changed lines with text such as + and −. Remember choices only while the tab is open.

Desktop: one request to open the file list, then one per expanded file; no serial requests before the list. Each file response ≤512 KiB; list page ≤128 KiB and 100 files. No diff polling. Existing status polling is one request per five seconds while visible (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:304`).

Keyboard: every row action is an always-rendered button, reachable by Tab, with an item-specific aria-label; Enter or Space activates it. During a write, disable Cancel and ignore Escape until the response or timeout. Otherwise Escape closes dialogs and returns focus to the trigger or list heading; after removal focus moves to the next row or heading. Announce errors and partial results as alerts, success and counts as status. Text contrast is at least 4.5:1. Use `text-muted-foreground` for muted text and icons, darker amber for notices, and focus rings and icon edges with at least 3:1 contrast. Use `role="status"` for loading and `role="alert"` for errors. Use `pointer-coarse:min-h-11 pointer-coarse:min-w-11` and 44 x 44 CSS pixel targets for coarse pointers, including existing tabs, Refresh, Stage All and the resize divider; fix hover-only and mouse-only controls as parity work. The divider’s 44 px coarse-pointer hit area sits outside the column edge, never over row actions. Changed-file rows are buttons; Stage and Unstage are always visible with path-specific aria-labels, and status badges have word labels.

The existing Changes, Stashes and Log tabs remain. A header overflow button opens the Git header menu. Put row actions beside, never inside, the item button. The plugin migration owns the overflow mount and branch selector. When opening a file or diff on a narrow screen, hide the overlay as the file tree does (`packages/kollabor-webui/frontend/src/components/code/CodeEditorView.tsx:325`).

Phone over PhoneLink: N/A; the phone does not load plugin code yet.

## Surfaces
Web UI: preserve the sidebar and editor at 1280 and 820 px; at 390 px use the existing 280 px overlay, closed by its title-bar toggle; dialogs fill the available screen. Phone over PhoneLink: unavailable until the phone loads plugin code (`packages/kollabor-webui/frontend/src/plugins/loader.ts:888`); do not claim phone support.

TUI: N/A: no terminal changes. CLI flags, slash commands and pipe mode: N/A. Desktop wrapper: use the same web UI; iOS/Android wrappers: no plugin feature until their host supports it. Agents and hub: no new agent tool or prompt; session daemon operations reach the selected remote computer. Engine and hooks: use the scoped session code bridge; add actions to `kollabor/code_service/git.py`, with no engine-local Git process and no new hook events.

## What people see
Changed Files; Expand File; Collapse File; Unified; Side By Side; Wrap Lines. Loading: "Loading commit…" and "Loading file diff…" Empty: "No changed files." Errors: "Could not load commit.", "Could not load file diff.", "Diff is too large to display.", "Binary file cannot be displayed."

For `invalid_cursor`, show "Could not load more files. Refresh and try again."

## Contract
Use plugin session-code POST actions `commit_files {commitHash, cursor}` -> `{header:{hash, author, date, subject, body}, files:[{path, oldPath, status, binary}], nextCursor}` and `commit_file_diff {commitHash, path, oldPath}` -> `{oldText, newText, binary}`. Validate immutable commit IDs and literal paths; expose a read-only editor-host callback for a structured virtual commit tab, retain pane/session/epoch fences. Compare root commits against the empty tree and merge commits against the first parent; label the first-parent choice in the tab. List workspace-relative paths using `--relative`, excluding files outside the workspace; validate each returned or requested path against the workspace gate. Validate commit IDs with `_commit_id`, paths with `_rel_path`, and use `--` before paths. Add both actions to `GIT_READ_ACTIONS` (`kollabor/code_service/git.py`). Bound each text response and report binary or oversized files; preserve renames, deletions and empty files.

No port is assumed for this structured view.

Reads retain `GIT_TIMEOUT` (30 seconds; `kollabor/code_service/git.py:29`). Keep the existing 512 KiB per-stream limit (`kollabor/code_service/git.py:30`); return an explicit size error on overflow. Paged actions use opaque `cursor`, `limit` capped at 100, `nextCursor`, and `invalid_cursor` for malformed cursors. On timeout send SIGTERM, then SIGKILL after 2 seconds; return `git_timeout`. Never delete `.git/index.lock`. If a later write fails on it, show "Git left a lock file. Remove .git/index.lock if no other Git command is running." On disconnect or timeout the outcome may be unknown: refresh affected state before any manual retry; never automatically retry a write.

Every new action raises `GitRequestError(status, code, message)` on failure. The existing envelope is `{success:false, error:{code,message}, detail:message}`; success is `{success:true, data}` (`kollabor/code_service/git.py:46`, `:53`, `:420`). Reuse `git_failed`, `git_timeout`, `git_output_too_large`, `path_outside_workspace` and the existing read-only refusal where applicable. A `400 unknown_action` hides that feature’s control and shows "Restart this agent to use <Feature>." There is no capability handshake.

New code: `invalid_cursor` (400). Reuse `invalid_commit`, `commit_not_found`, `invalid_path` and `path_outside_workspace`. Label merge comparisons "Compared with first parent."

## Configuration
No new setting. New global `plugins.git.enabled`, added by #1673, defaults to true and is changed in Settings > Plugins, subject to #1673 implementing bundled discovery. No new `/config` command or environment variable. Request limits and policy checks are fixed in code to bound resource use and enforce the trust boundary.

## Packaging
Bundled Git plugin (#1673): enabled by default in Settings > Plugins, with its entry at today’s Git location (Owner, 2026-12-20). #1673 must deliver: bundled lifecycle, editor slot, selected workspace and identity, daemon transport, folder boundary, visibility and retention. Git operations remain in the core daemon. The owner chose the plugin so the panel can be disabled.

Generated text, if later added, must use the Utility profile selected in Settings > Providers > Profiles, never a hardcoded model (Owner, 2026-12-20). The existing resolver reads `kollabor.llm.jobs`, resolves Utility and falls back to Default when its primary is empty (`packages/kollabor-ai/src/kollabor_ai/jobs.py:26`, `packages/kollabor-ai/src/kollabor_ai/jobs.py:82`). This feature generates no text.

## Security and privacy
The bundled Git plugin is first-party code in the web UI page; its scoped bridge prevents mistakes, not malicious plugin code. Third-party plugin sandboxing is out of scope. The bridge allows exactly the names in `ACTIONS` and `GIT_READ_ACTIONS` in `kollabor/code_service/git.py`. Add this feature’s actions to those tables only. The bridge also allows the existing file-tree status read; no file writes or terminal access. The browser crosses the authenticated engine-to-session-daemon boundary; validate on the daemon, preserve code enable, read-only and outside-workspace gates (`kollabor/code_service/__init__.py:51`, `kollabor/code_service/settings.py:77`). Use argument arrays, validate refs and paths, do not execute shell text or repository-supplied scripts. The relay can see only transport metadata if the existing encrypted transport provides that guarantee; verify its actual contract before implementation. Git output and diffs may contain secrets. Show them only in this session’s panel; never log them or send them to a model except through confirmed review (spec 20). No redaction is promised. Render repository and remote strings as text, never HTML. Build diff highlighting from text spans, never HTML.

## Scenarios
If a file is expanded and its content is text within the limit, then its diff appears. If it is collapsed or binary, then no text diff is displayed; binary is labeled.

## Failure modes
1. Missing commit: show error.
2. Missing file or malformed path: reject.
3. Oversized diff: explain limit.
4. Binary: show binary message.
5. Daemon disconnect: retain list and allow retry.
6. Workspace changes during load: discard stale response.
7. Read-only mode: permit reads only.

## Decisions
Owner, 2026-12-20: ship this inside the default-on bundled Git plugin at the existing entry; allow disabling it in Settings > Plugins. Owner, 2026-12-20: any generated text uses the Utility profile, so provider choice remains configurable. Remaining behavior in this draft is proposed for review.

## Build plan
The plugin entry is `bundles/plugins/git/web/src/index.tsx`.
Step 0: mockup approved by the owner before any code.
Follow the shared order in `docs/specs/git-plugin.md`: #3065, #1673, then features by priority score. Only one lane at a time owns `kollabor/code_service/git.py`; each starts from the merged preceding lane. The daemon lane adds its actions to `ACTIONS` and `GIT_READ_ACTIONS` as applicable and owns its read-only gate additions in `kollabor/code_service/__init__.py`.
1. #1673 editor callback: `packages/kollabor-webui/frontend/src/plugins/sdk.ts`, `packages/kollabor-webui/frontend/src/plugins/surfaces.tsx`, `packages/kollabor-webui/frontend/src/components/code/CodeEditorView.tsx`; delivers a structured read-only virtual tab after the existing patch-flow parity pass.
2. Daemon: `kollabor/code_service/git.py`, `tests/unit/test_issue_<N>_commit_diff.py`; waits on contract and preceding plugin UI lanes that own shared files.
3. Plugin UI: `bundles/plugins/git/web/src/commit-diff.tsx`, `packages/kollabor-webui/frontend/tests/commit-diff-<N>.test.tsx`; waits on editor callback and daemon.
4. Docs: `docs/features/code-shell.md`, `changes/<N>.added.md`; waits on final controls.

## Test plan
Red-first: `tests/unit/test_issue_<N>_commit_diff.py` covers root, merge, rename, binary, size and path validation; `packages/kollabor-webui/frontend/tests/commit-diff-<N>.test.tsx` covers expansion, layout, wrapping and stale loads.

Run each new or changed required-suite Python test file 20 times; any non-quarantined failure blocks the PR. Test with isolated repositories and no network. Create and run a feature JSON test in `tests/tmux/specs/` for startup and plugin lifecycle (`CLAUDE.md:258`); browser proof covers the web UI. Live proof: exercise the desktop web UI at 1280, 820 and 390 px, local and remote daemon, with the plugin enabled and disabled; include screenshots and accessibility checks; an independent vision reviewer checks screenshots at 1280, 820 and 390 px, and the UI is held if none is available; phone proof is blocked until plugin loading exists. Sweep retained editor tabs, workspace changes, hidden polling and read-only policy.

## Measuring success
Kollab has no usage telemetry yet (#421), so success is measured on fixtures, not counted in the field. A scripted desktop browser run over a fixture set (rename, delete, binary, empty file, merge commit, root commit, a 3,000-line file): every changed file appears once, expands to the right diff, and unified and side-by-side views show identical hunks. Target all fixtures passing at 1280, 820 and 390 px.

## Docs, site and changelog
Update `docs/features/code-shell.md`, the relevant `docs/reference/agent-guide/` page, and in-app Learn/help. README and CLAUDE.md: update only if their described behavior changes. What's New: add the user-facing change. kollabor.ai landing page, docs, screenshots and demo video: update the Git material if it depicts the changed screen. Add `changes/<N>.added.md`; do not edit the consolidated changelog.

## Open questions
Child issue number and corresponding test and changelog filenames must be assigned before implementation.
