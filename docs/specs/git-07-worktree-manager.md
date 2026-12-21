# feat(webui): manage worktrees from the Git panel

Issue: parent #3068 (own issue filed after review)  
Status: Draft  
Owner: Web UI  
Priority score: 3.33 | Blocks go-live: no

## Problem
People assigning parallel agent work need separate worktrees. Current Git actions contain no create or remove worktree action (`kollabor/code_service/git.py:407`, `kollabor/code_service/git.py:758`); folder discovery already knows linked worktrees (`kollabor/code_service/folders.py:6`). Frequency and the need for one per agent are assumptions.

## Goal and non-goals
Create, inspect, switch to and safely remove a worktree associated with one agent. Non-goals: changing an agent’s running process cwd, automatic cleanup, forced removal or branch deletion.

## Value and priority
| Factor | Scale | Score | Why |
|---|---|---:|---|
| Value | 1–5 | 5 | Enables the stated workflow or reduces its friction. |
| Reach | 1–5 | 3 | Estimated frequency among Git users; not measured. |
| Confidence | 1–3 | 2 | Owner requested the feature; usage is not measured. |
| Effort | 1–8 | 8 | Estimated implementation and integration effort. |
| Upkeep | 0–2 | 1 | Git and plugin contracts need ongoing care. |

Priority score = 5 x 3 x 2 / (8 + 1) = 3.33. This does not block go-live: it extends an existing workflow.

## User experience
Open Worktrees in a read-only editor tab, see paths, branches, dirty state and agent assignments. Choose Create Worktree, pick an agent, base ref, new branch and destination, then confirm. Open Worktree opens the worktree as the selected editor workspace, without moving running processes. Remove requires a confirmation and refuses dirty or active worktrees. After safety checks, removal clears any assignment; an agent currently running there blocks removal.

Desktop: one list request on opening; one request per create, switch or confirmed remove, followed by one list refresh. Each response ≤128 KiB; paginate beyond 100 rows. No manager polling; existing status poll runs once per five seconds only when visible (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:304`).

Keyboard: every row action is an always-rendered button, reachable by Tab, with an item-specific aria-label; Enter or Space activates it. During a write, disable Cancel and ignore Escape until the response or timeout. Otherwise Escape closes dialogs and returns focus to the trigger or list heading; after removal focus moves to the next row or heading. Announce errors and partial results as alerts, success and counts as status. Text contrast is at least 4.5:1. Use `text-muted-foreground` for muted text and icons, darker amber for notices, and focus rings and icon edges with at least 3:1 contrast. Use `role="status"` for loading and `role="alert"` for errors. Use `pointer-coarse:min-h-11 pointer-coarse:min-w-11` and 44 x 44 CSS pixel targets for coarse pointers, including existing tabs, Refresh, Stage All and the resize divider; fix hover-only and mouse-only controls as parity work. The divider’s 44 px coarse-pointer hit area sits outside the column edge, never over row actions. Changed-file rows are buttons; Stage and Unstage are always visible with path-specific aria-labels, and status badges have word labels.

The existing Changes, Stashes and Log tabs remain. A header overflow button opens the Git header menu. Put row actions beside, never inside, the item button. The plugin migration owns the overflow mount and branch selector. When opening a file or diff on a narrow screen, hide the overlay as the file tree does (`packages/kollabor-webui/frontend/src/components/code/CodeEditorView.tsx:325`).

Phone over PhoneLink: N/A; the phone does not load plugin code yet.

## Surfaces
Web UI: preserve the sidebar and editor at 1280 and 820 px; at 390 px use the existing 280 px overlay, closed by its title-bar toggle; dialogs fill the available screen. Phone over PhoneLink: unavailable until the phone loads plugin code (`packages/kollabor-webui/frontend/src/plugins/loader.ts:888`); do not claim phone support.

TUI: N/A: no terminal changes. CLI flags, slash commands and pipe mode: N/A. Desktop wrapper: use the same web UI; iOS/Android wrappers: no plugin feature until their host supports it. Agents and hub: no new agent tool or prompt; session daemon operations reach the selected remote computer. Engine and hooks: use the scoped session code bridge; add actions to `kollabor/code_service/git.py`, with no engine-local Git process and no new hook events.

## What people see
Worktrees; Create Worktree; Agent; Base Ref; New Branch; Path; Open Worktree; Remove; Cancel. Loading: "Loading worktrees…" Empty: "No linked worktrees." Errors: "Could not load worktrees.", "Worktree has changes.", "Worktree is in use.", "Could not create worktree.", "Could not remove worktree."

Error mapping: `invalid_agent` → "Agent is unavailable." `path_exists` → "Path already exists." `branch_in_use` → "Branch is already checked out." `worktree_in_use` → "Worktree is in use by an agent." `worktree_dirty` → "Worktree has changes." `worktree_ignored` → "Worktree has ignored files." `worktree_detached` → "Worktree has a detached HEAD." `head_moved` → "Worktree changed. Refresh and try again."

## Contract
The shared repository lock is an OS file lock on `<git-common-dir>/kollab-write.lock`, using `kollabor_config.file_lock.locked_file`. Every Git write and editor save inside the repository takes it across sessions and daemons. The plugin spec daemon lane builds it. External Git does not honor it.

Daemon actions `list_worktrees`, `create_worktree {agentId, baseRef, branch, path}`, `switch_worktree {path}`, `remove_worktree {path, expectedHead}`. List returns `{worktrees:[{path, branch, head, dirty, agentId, inUse}]}`. Persist assignment atomically in `kollab/worktrees.json` under the repository common Git directory (`git rev-parse --git-common-dir`), local to that repository and never committed, keyed by agent ID, with at most one live assignment per agent and one agent per worktree; reconcile externally removed worktrees explicitly. Switch validates then returns a folder for the existing editor picker; it does not alter an agent cwd. Remove rechecks canonical registered path, ownership, dirty/untracked state, active use, ignored files and detached HEAD immediately before Git removal; refuse if any are present. After successful removal clear its assignment; never force or delete a branch. Use the repository lock built by #1673 and keyed by the common Git directory; external Git does not honor it, so recheck and refuse unsafe changes. Read hub presence on the daemon computer for every agent folder. Refuse removal when any agent folder is the worktree or lies inside it; refuse if presence cannot be read. Apply this on remote daemons too. The UI disables Remove when `dirtyPathsUnder(root)` finds an unsaved editor buffer under the worktree and shows "Save or close <file> first." Plugin lane 2 adds this host call using this page’s editor store. Other browser windows are not seen. Mark a worktree removing under the shared lock and make session start take that lock and refuse the path until removal ends. For a worktree marked as from a PR, assign and start require the #3093 folder trust list; refuse until trusted. The canonical destination must be under the selected workspace root, its parent must exist, and `lexists` must report the destination absent; enforce workspace policy. Validate branch with `_ref_name` and `git check-ref-format`, expected HEAD with `_commit_id`, and put `--` before paths. For remote refs use `-c core.hooksPath=<empty directory>` and test that post-checkout does not run. Add `list_worktrees` to `GIT_READ_ACTIONS` (`kollabor/code_service/git.py`).

Marcode contracts define create/remove (`packages/contracts/src/git.ts:162`, `packages/contracts/src/git.ts:185`), and its driver rejects option-like refs and resolves the removal path (`apps/server/src/vcs/GitVcsDriverCore.ts:7269`, `apps/server/src/vcs/GitVcsDriverCore.ts:8053`). Port add/remove and explicit results; full ref-format and path validation is this project’s own work; drop force removal and automatic cleanup. Agent assignment is new.

Worktree creation and removal use a 60-second write timeout. Reads retain `GIT_TIMEOUT` (30 seconds; `kollabor/code_service/git.py:29`). Keep the existing 512 KiB per-stream limit (`kollabor/code_service/git.py:30`); return an explicit size error on overflow. Paged actions use opaque `cursor`, `limit` capped at 100, `nextCursor`, and `invalid_cursor` for malformed cursors. On timeout send SIGTERM, then SIGKILL after 2 seconds; return `git_timeout`. Never delete `.git/index.lock`. If a later write fails on it, show "Git left a lock file. Remove .git/index.lock if no other Git command is running." On disconnect or timeout the outcome may be unknown: refresh affected state before any manual retry; never automatically retry a write.

Every new action raises `GitRequestError(status, code, message)` on failure. The existing envelope is `{success:false, error:{code,message}, detail:message}`; success is `{success:true, data}` (`kollabor/code_service/git.py:46`, `:53`, `:420`). Reuse `git_failed`, `git_timeout`, `git_output_too_large`, `path_outside_workspace` and the existing read-only refusal where applicable. A `400 unknown_action` hides that feature’s control and shows "Restart this agent to use <Feature>." There is no capability handshake.

New codes: `invalid_agent` (400), `path_exists` (409), `branch_in_use` (409), `worktree_in_use` (409), `worktree_dirty` (409), `worktree_ignored` (409), `worktree_detached` (409) and `head_moved` (409). Extend `GitRequestError`, `serve` and `_fail` to pass optional partial-result `data`; the first daemon lane owns this shared envelope. A partial failure adds `data: {path, branch, head}` to the failure envelope, with unknown fields null. Show "Path already exists.", "Branch is already checked out.", "Worktree is in use by an agent.", "Worktree created.", "Worktree removed." and "Git is read only for this agent."

## Configuration
No new setting. New global `plugins.git.enabled`, added by #1673, defaults to true and is changed in Settings > Plugins, subject to #1673 implementing bundled discovery. No new `/config` command or environment variable. Request limits and policy checks are fixed in code to bound resource use and enforce the trust boundary.

## Packaging
Bundled Git plugin (#1673): enabled by default in Settings > Plugins, with its entry at today’s Git location (Owner, 2026-12-20). #1673 must deliver: bundled lifecycle, editor slot, selected workspace and identity, daemon transport, folder boundary, visibility and retention. Git operations remain in the core daemon. The owner chose the plugin so the panel can be disabled.

Generated text, if later added, must use the Utility profile selected in Settings > Providers > Profiles, never a hardcoded model (Owner, 2026-12-20). The existing resolver reads `kollabor.llm.jobs`, resolves Utility and falls back to Default when its primary is empty (`packages/kollabor-ai/src/kollabor_ai/jobs.py:26`, `packages/kollabor-ai/src/kollabor_ai/jobs.py:82`). This feature generates no text.

## Security and privacy
The bundled Git plugin is first-party code in the web UI page; its scoped bridge prevents mistakes, not malicious plugin code. Third-party plugin sandboxing is out of scope. The bridge allows exactly the names in `ACTIONS` and `GIT_READ_ACTIONS` in `kollabor/code_service/git.py`. Add this feature’s actions to those tables only. The bridge also allows the existing file-tree status read; no file writes or terminal access. The browser crosses the authenticated engine-to-session-daemon boundary; validate on the daemon, preserve code enable, read-only and outside-workspace gates (`kollabor/code_service/__init__.py:51`, `kollabor/code_service/settings.py:77`). Use argument arrays, validate refs and paths, do not execute shell text or repository-supplied scripts. The relay can see only transport metadata if the existing encrypted transport provides that guarantee; verify its actual contract before implementation. Git output and diffs may contain secrets. Show them only in this session’s panel; never log them or send them to a model except through confirmed review (spec 20). No redaction is promised. Render repository and remote strings as text, never HTML. Build diff highlighting from text spans, never HTML.

## Scenarios
If an agent has no assignment and the path and branch are free, then creation assigns its new worktree. If an agent already has a worktree or the target is in use, then no second assignment or removal occurs. If its assigned agent is not running and safety checks pass, removal clears the assignment.

## Failure modes
1. Invalid agent or ref: reject.
2. Path exists: refuse.
3. Branch is checked out elsewhere: refuse.
4. Dirty or untracked files: refuse removal.
5. Agent/session is using it: refuse removal.
6. Concurrent change: recheck under lock and report conflict.
7. Disk or Git failure: show partial state without deleting files.
8. Policy denial: explain read-only.

## Decisions
Owner, 2026-12-20: ship this inside the default-on bundled Git plugin at the existing entry; allow disabling it in Settings > Plugins. Owner, 2026-12-20: any generated text uses the Utility profile, so provider choice remains configurable. Remaining behavior in this draft is proposed for review.

## Build plan
The plugin entry is `bundles/plugins/git/web/src/index.tsx`.
#3093 must deliver the shared folder trust list before PR worktrees can be assigned or started. Hub presence supplies agent folders; #1673 host supplies selected agent identity.
Step 0: mockup approved by the owner before any code.
Follow the shared order in `docs/specs/git-plugin.md`: #3065, #1673, then features by priority score. Only one lane at a time owns `kollabor/code_service/git.py`; each starts from the merged preceding lane. The daemon lane adds its actions to `ACTIONS` and `GIT_READ_ACTIONS` as applicable and owns its read-only gate additions in `kollabor/code_service/__init__.py`.
1. Git-plugin lane 2 host prerequisite: `packages/kollabor-webui/frontend/src/plugins/sdk.ts`, `packages/kollabor-webui/frontend/src/plugins/surfaces.tsx`, `packages/kollabor-webui/frontend/src/components/code/CodeEditorView.tsx`; deliver editor slot, selected workspace, transport and `dirtyPathsUnder(root)`.
2. Daemon and assignment: `kollabor/code_service/git.py`, `kollabor/code_service/worktrees.py`, `tests/unit/test_issue_<N>_worktrees.py`; waits on transport, the agent identity contract and preceding daemon lanes; shared daemon files have one owner at a time.
3. Plugin UI: `bundles/plugins/git/web/src/worktrees.tsx`, `packages/kollabor-webui/frontend/tests/worktrees-<N>.test.tsx`; waits on contract and preceding plugin UI lanes that own shared files.
4. Docs: `docs/features/code-shell.md`, `changes/<N>.added.md`; waits on final UI.

## Test plan
Red-first: `tests/unit/test_issue_<N>_worktrees.py` covers presence unavailable, nested agent folders, start/removal races, untrusted PR assignment, path validation, dirty, ignored, detached and active refusal, assignment clearing, post-checkout hook suppression and partial failures; `packages/kollabor-webui/frontend/tests/worktrees-<N>.test.tsx` covers switch, removal confirmation and the unsaved-buffer gate, including its current-page scope.

Run each new or changed required-suite Python test file 20 times; any non-quarantined failure blocks the PR. Test with isolated repositories and no network. Create and run a feature JSON test in `tests/tmux/specs/` for startup and plugin lifecycle (`CLAUDE.md:258`); browser proof covers the web UI. Live proof: exercise the desktop web UI at 1280, 820 and 390 px, local and remote daemon, with the plugin enabled and disabled; include screenshots and accessibility checks; an independent vision reviewer checks screenshots at 1280, 820 and 390 px, and the UI is held if none is available; phone proof is blocked until plugin loading exists. Sweep retained editor tabs, workspace changes, hidden polling and read-only policy.

## Measuring success
In desktop trials, 10 of 10 clean create/switch/remove journeys preserve all other worktrees; record Git state before and after.

## Docs, site and changelog
Update `docs/features/code-shell.md`, the relevant `docs/reference/agent-guide/` page, and in-app Learn/help. README and CLAUDE.md: update only if their described behavior changes. What's New: add the user-facing change. kollabor.ai landing page, docs, screenshots and demo video: update the Git material if it depicts the changed screen. Add `changes/<N>.added.md`; do not edit the consolidated changelog.

## Open questions
Child issue number and corresponding test and changelog filenames must be assigned before implementation.
