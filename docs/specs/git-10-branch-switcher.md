# feat(webui): branch switcher with details, search and stash-and-switch

Issue: parent #3068 (own issue filed after review)  
Status: Draft  
Owner: Web UI  
Priority score: 6 | Blocks go-live: no

## Problem
The existing selector already lists local and remote branches and shows tracking and dates (`packages/kollabor-webui/frontend/src/components/code/git/branch-selector.tsx:84`, `packages/kollabor-webui/frontend/src/components/code/git/branch-selector.tsx:455`). The daemon supplies commit hash and date but not author or per-branch ahead/behind (`kollabor/code_service/git.py:339`). Search and a dirty-tree stash-and-switch flow are not present in this selector. Frequency and user impact are assumptions.

## Goal and non-goals
Search local and remote branches, inspect commit and tracking details, and explicitly stash changes before switching. Non-goals: automatic fetch, automatic stash reapplication, generated branch names, or force checkout.

## Value and priority
| Factor | Scale | Score | Why |
|---|---|---:|---|
| Value | 1–5 | 3 | Enables the stated workflow or reduces its friction. |
| Reach | 1–5 | 4 | Estimated frequency among Git users; not measured. |
| Confidence | 1–3 | 3 | The owner asked for this directly on 2026-12-20 after using the panel. |
| Effort | 1–8 | 5 | Estimated implementation and integration effort. |
| Upkeep | 0–2 | 1 | Git and plugin contracts need ongoing care. |

Priority score = 3 x 4 x 3 / (5 + 1) = 6. This does not block go-live: it extends an existing workflow.

## User experience
Open Switch Branch and search in a dialog with a labelled search field and a keyboard-reachable results list. Name each result from its visible fields and keep Checkout and Delete as separate buttons. Each result shows branch, last commit subject and short hash, author, date, and ahead/behind relative to its upstream; a missing tracking ref says No Upstream, and failed reads say Unknown. Choose a branch. If the tree is dirty, offer Stash And Switch or Cancel; explain that the stash remains on the original branch and is not automatically applied. Include staged, unstaged and untracked changes; refuse unresolved conflicts. Remote selection creates a local tracking branch only after confirmation and checks for name collisions.

Desktop: one request for the first search page, one per later page or debounced query; one request for switch or stash-and-switch, then one status refresh. Page ≤128 KiB and 50 entries. No network fetch. Preserve query and cursor across branch polling; existing status poll runs once per five seconds when visible; branch polling runs only while its menu is open (`packages/kollabor-webui/frontend/src/components/code/git/branch-selector.tsx:226`). Stop both when hidden.

Keyboard: every row action is an always-rendered button, reachable by Tab, with an item-specific aria-label; Enter or Space activates it. During a write, disable Cancel and ignore Escape until the response or timeout. Otherwise Escape closes dialogs and returns focus to the trigger or list heading; after removal focus moves to the next row or heading. Announce errors and partial results as alerts, success and counts as status. Text contrast is at least 4.5:1. Use `text-muted-foreground` for muted text and icons, darker amber for notices, and focus rings and icon edges with at least 3:1 contrast. Use `role="status"` for loading and `role="alert"` for errors. Use `pointer-coarse:min-h-11 pointer-coarse:min-w-11` and 44 x 44 CSS pixel targets for coarse pointers, including existing tabs, Refresh, Stage All and the resize divider; fix hover-only and mouse-only controls as parity work. The divider’s 44 px coarse-pointer hit area sits outside the column edge, never over row actions. Changed-file rows are buttons; Stage and Unstage are always visible with path-specific aria-labels, and status badges have word labels.

The existing Changes, Stashes and Log tabs remain. A header overflow button opens the Git header menu. Put row actions beside, never inside, the item button. The plugin migration owns the overflow mount and branch selector. When opening a file or diff on a narrow screen, hide the overlay as the file tree does (`packages/kollabor-webui/frontend/src/components/code/CodeEditorView.tsx:325`).

Phone over PhoneLink: N/A; the phone does not load plugin code yet.

## Surfaces
Web UI: preserve the sidebar and editor at 1280 and 820 px; at 390 px use the existing 280 px overlay, closed by its title-bar toggle; dialogs fill the available screen. Phone over PhoneLink: unavailable until the phone loads plugin code (`packages/kollabor-webui/frontend/src/plugins/loader.ts:888`); do not claim phone support.

TUI: N/A: no terminal changes. CLI flags, slash commands and pipe mode: N/A. Desktop wrapper: use the same web UI; iOS/Android wrappers: no plugin feature until their host supports it. Agents and hub: no new agent tool or prompt; session daemon operations reach the selected remote computer. Engine and hooks: use the scoped session code bridge; add actions to `kollabor/code_service/git.py`, with no engine-local Git process and no new hook events.

## What people see
Switch Branch; Search Branches; No Upstream; Local Branches; Remote Branches; Last Commit; Author; Date; Ahead; Behind; Unknown; Stash And Switch; Cancel. Loading: "Loading branches…" Empty: "No matching branches." Errors: "Could not load branches.", "Could not stash changes.", "Stash created but branch was not switched: <branch> — <message>.", "Branch is already checked out.", "Resolve conflicts before switching."

Error mapping: `invalid_cursor` → "Could not load more branches. Refresh and try again." `branch_exists` → "Branch name already exists." `head_moved` → "Branch changed. Refresh and try again." `unmerged_changes` → "Resolve conflicts before switching."

## Contract
The shared repository lock is an OS file lock on `<git-common-dir>/kollab-write.lock`, using `kollabor_config.file_lock.locked_file`. Every Git write and editor save inside the repository takes it across sessions and daemons. The plugin spec daemon lane builds it. External Git does not honor it.

Extend `list_branches {query, cursor, limit}` to return `{branches:[{name, isRemote, isCurrent, tracking, lastCommit, lastCommitDate, subject, author, date, ahead, behind}], current, defaultBranch, nextCursor}` with nullable unknown counts. When neither cursor nor limit is supplied return the existing full unpaged list. Use the existing `LOG_SEP` separator pattern (`kollabor/code_service/git.py:33`) for branch rows instead of `|`. The response echoes accepted query and cursor; disable search results until the echo matches the request. Search and paginate on the daemon, no network fetch; remote means locally known tracking refs. Add `create_tracking_branch {target, branchName, expectedHead}` with collision checks and `stash_and_switch {target, expectedHead}`: add HEAD SHA to status and use the shared #1673 repository lock keyed by the common Git directory; external Git bypasses it. Recheck HEAD, full worktree status and policy; refuse if an ignored path collides with a target-tracked path: "<path> is ignored here but tracked on <branch>; move it first." Then create a stash including untracked changes with a unique message token, locate that token in the stash list and return its commit, then switch; return `{stashCommit, current, switched}` even on partial failure. Preserve staged content in the stash; no auto-apply. Never delete the stash after a failed switch.

Marcode’s ref contract supports query, kind and cursor (`packages/contracts/src/git.ts:149`) and the driver reads current branch separately from its snapshot (`apps/server/src/vcs/GitVcsDriverCore.ts:6734`). Port bounded search and fresh current-ref handling; drop its cache machinery unless needed and its RPC transport. Metadata and stash-and-switch require additional work.

Stash writes use a 60-second timeout. Reads retain `GIT_TIMEOUT` (30 seconds; `kollabor/code_service/git.py:29`). Keep the existing 512 KiB per-stream limit (`kollabor/code_service/git.py:30`); return an explicit size error on overflow. Paged actions use opaque `cursor`, `limit` capped at 100, `nextCursor`, and `invalid_cursor` for malformed cursors. On timeout send SIGTERM, then SIGKILL after 2 seconds; return `git_timeout`. Never delete `.git/index.lock`. If a later write fails on it, show "Git left a lock file. Remove .git/index.lock if no other Git command is running." On disconnect or timeout the outcome may be unknown: refresh affected state before any manual retry; never automatically retry a write.

Every new action raises `GitRequestError(status, code, message)` on failure. The existing envelope is `{success:false, error:{code,message}, detail:message}`; success is `{success:true, data}` (`kollabor/code_service/git.py:46`, `:53`, `:420`). Reuse `git_failed`, `git_timeout`, `git_output_too_large`, `path_outside_workspace` and the existing read-only refusal where applicable. A `400 unknown_action` hides that feature’s control and shows "Restart this agent to use <Feature>." There is no capability handshake.

New codes: `invalid_cursor` (400), `branch_exists` (409), `head_moved` (409) and `unmerged_changes` (409). Extend `GitRequestError`, `serve` and `_fail` to pass optional partial-result `data`; the first daemon lane owns this shared envelope. A partial failure adds `data: {stashCommit, current, switched}` to the failure envelope, with unknown fields null. Show "Branch switched.", "Branch name already exists.", "Git is read only for this agent." and "Changes were stashed; apply them manually when ready." On partial failure show "Stash created but branch was not switched: <branch> — <message>."

## Configuration
No new setting. New global `plugins.git.enabled`, added by #1673, defaults to true and is changed in Settings > Plugins, subject to #1673 implementing bundled discovery. No new `/config` command or environment variable. Request limits and policy checks are fixed in code to bound resource use and enforce the trust boundary.

## Packaging
Bundled Git plugin (#1673): enabled by default in Settings > Plugins, with its entry at today’s Git location (Owner, 2026-12-20). #1673 must deliver: bundled lifecycle, editor slot, selected workspace and identity, daemon transport, folder boundary, visibility and retention. Git operations remain in the core daemon. The owner chose the plugin so the panel can be disabled.

Generated text, if later added, must use the Utility profile selected in Settings > Providers > Profiles, never a hardcoded model (Owner, 2026-12-20). The existing resolver reads `kollabor.llm.jobs`, resolves Utility and falls back to Default when its primary is empty (`packages/kollabor-ai/src/kollabor_ai/jobs.py:26`, `packages/kollabor-ai/src/kollabor_ai/jobs.py:82`). This feature generates no text.

## Security and privacy
The bundled Git plugin is first-party code in the web UI page; its scoped bridge prevents mistakes, not malicious plugin code. Third-party plugin sandboxing is out of scope. The bridge allows exactly the names in `ACTIONS` and `GIT_READ_ACTIONS` in `kollabor/code_service/git.py`. Add this feature’s actions to those tables only. The bridge also allows the existing file-tree status read; no file writes or terminal access. The browser crosses the authenticated engine-to-session-daemon boundary; validate on the daemon, preserve code enable, read-only and outside-workspace gates (`kollabor/code_service/__init__.py:51`, `kollabor/code_service/settings.py:77`). Use argument arrays, validate refs and paths, do not execute shell text or repository-supplied scripts. The relay can see only transport metadata if the existing encrypted transport provides that guarantee; verify its actual contract before implementation. Git output and diffs may contain secrets. Show them only in this session’s panel; never log them or send them to a model except through confirmed review (spec 20). No redaction is promised. Render repository and remote strings as text, never HTML. Build diff highlighting from text spans, never HTML.

## Scenarios
If the tree is clean and a branch is available, then switching needs no stash. If the tree is dirty and the person confirms Stash And Switch, then changes are stashed before switching; if switching fails, the stash remains and its identity is shown.

## Failure modes
1. No upstream: show No Upstream; failed reads show Unknown.
2. Invalid or missing ref: reject.
3. Branch checked out elsewhere: refuse.
4. Unmerged files: refuse stash and switch.
5. Stash succeeds but switch fails: show the retained stash branch and message and retain it.
6. Stale HEAD: abort and refresh.
7. Remote branch local name collision: ask for a different name.
8. Read-only policy: allow listing, reject writes.

## Decisions
Owner, 2026-12-20: ship this inside the default-on bundled Git plugin at the existing entry; allow disabling it in Settings > Plugins. Owner, 2026-12-20: any generated text uses the Utility profile, so provider choice remains configurable. Remaining behavior in this draft is proposed for review.

## Build plan
The plugin entry is `bundles/plugins/git/web/src/index.tsx`.
Step 0: mockup approved by the owner before any code.
Follow the shared order in `docs/specs/git-plugin.md`: #3065, #1673, then features by priority score. Only one lane at a time owns `kollabor/code_service/git.py`; each starts from the merged preceding lane. The daemon lane adds its actions to `ACTIONS` and `GIT_READ_ACTIONS` as applicable and owns its read-only gate additions in `kollabor/code_service/__init__.py`.
1. Git-plugin lane 2 host: `packages/kollabor-webui/frontend/src/plugins/sdk.ts`, `packages/kollabor-webui/frontend/src/plugins/surfaces.tsx`, `packages/kollabor-webui/frontend/src/components/code/CodeEditorView.tsx`; delivers transport and visibility.
2. Daemon: `kollabor/code_service/git.py`, `tests/unit/test_issue_<N>_branch_switch.py`; waits on transport and the preceding Git daemon lane; shared daemon files have one owner at a time.
3. Plugin UI: `bundles/plugins/git/web/src/branch-selector.tsx`, `packages/kollabor-webui/frontend/tests/branch-switch-<N>.test.tsx`; waits on contract and preceding plugin UI lanes that own shared files.
4. Docs: `docs/features/code-shell.md`, `changes/<N>.added.md`; waits on final labels.

## Test plan
Red-first: `tests/unit/test_issue_<N>_branch_switch.py` covers pagination, unpaged response compatibility, delimiter characters, ignored target collisions, absent upstream, untracked files, conflicts, races and partial failure; `packages/kollabor-webui/frontend/tests/branch-switch-<N>.test.tsx` covers search, metadata, confirmation and hidden polling.

Run each new or changed required-suite Python test file 20 times; any non-quarantined failure blocks the PR. Test with isolated repositories and no network. Create and run a feature JSON test in `tests/tmux/specs/` for startup and plugin lifecycle (`CLAUDE.md:258`); browser proof covers the web UI. Live proof: exercise the desktop web UI at 1280, 820 and 390 px, local and remote daemon, with the plugin enabled and disabled; include screenshots and accessibility checks; an independent vision reviewer checks screenshots at 1280, 820 and 390 px, and the UI is held if none is available; phone proof is blocked until plugin loading exists. Sweep retained editor tabs, workspace changes, hidden polling and read-only policy.

## Measuring success
Kollab has no usage telemetry yet (#421), so success is measured on fixtures, not counted in the field. A scripted desktop browser run on a fixture with 500 local and remote branches: search finds a named branch in one request, details match `git for-each-ref`, and Stash And Switch with staged, unstaged and untracked changes leaves all of them in one named stash and lands on the target branch. Target 20 of 20.

## Docs, site and changelog
Update `docs/features/code-shell.md`, the relevant `docs/reference/agent-guide/` page, and in-app Learn/help. README and CLAUDE.md: update only if their described behavior changes. What's New: add the user-facing change. kollabor.ai landing page, docs, screenshots and demo video: update the Git material if it depicts the changed screen. Add `changes/<N>.added.md`; do not edit the consolidated changelog.

## Open questions
Child issue number and corresponding test and changelog filenames must be assigned before implementation.
