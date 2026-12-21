# feat(webui): check out a pull request into its own worktree

Issue: parent #3068 (own issue filed after review)  
Status: Draft  
Owner: Web UI  
Priority score: 3.33 | Blocks go-live: no

## Problem
A person reviewing a pull request needs a separate checkout. The current daemon actions cover branch, stash, log and status, but provide no PR checkout action (`kollabor/code_service/git.py:407`, `kollabor/code_service/git.py:758`). Frequency and demand are assumptions; no usage measurement is available.

## Goal and non-goals
Create a separate worktree at the resolved PR head without changing the current checkout. Non-goals: creating, merging or editing PRs; overwriting a worktree; running setup scripts; automatic agent assignment.

## Value and priority
| Factor | Scale | Score | Why |
|---|---|---:|---|
| Value | 1–5 | 5 | Enables the stated workflow or reduces its friction. |
| Reach | 1–5 | 2 | Estimated frequency among Git users; not measured. |
| Confidence | 1–3 | 2 | Owner requested the feature; usage is not measured. |
| Effort | 1–8 | 5 | Estimated implementation and integration effort. |
| Upkeep | 0–2 | 1 | Git and plugin contracts need ongoing care. |

Priority score = 5 x 2 x 2 / (5 + 1) = 3.33. This does not block go-live: it extends an existing workflow.

## User experience
Choose Check Out Pull Request, enter a number or URL, review repository, PR number, head SHA, branch and destination, then confirm Create Worktree. On success select Open Worktree or Stay in Current Workspace; these replace Cancel after success. The row says "From PR #<n> · Not trusted". A URL must identify the selected repository; a number uses its configured remote. Resolve and fetch only after the user submits. Show a loading state until resolution completes.

Desktop budget after panel is visible: one request to resolve, then one request after confirmation to create; open is local UI navigation. Each response ≤64 KiB, enforced; oversized data errors. Existing visible status poll is one request per five seconds; no PR polling, and hidden panel stops its polling (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:304`).

Keyboard: every row action is an always-rendered button, reachable by Tab, with an item-specific aria-label; Enter or Space activates it. During a write, disable Cancel and ignore Escape until the response or timeout. Otherwise Escape closes dialogs and returns focus to the trigger or list heading; after removal focus moves to the next row or heading. Announce errors and partial results as alerts, success and counts as status. Text contrast is at least 4.5:1. Use `text-muted-foreground` for muted text and icons, darker amber for notices, and focus rings and icon edges with at least 3:1 contrast. Use `role="status"` for loading and `role="alert"` for errors. Use `pointer-coarse:min-h-11 pointer-coarse:min-w-11` and 44 x 44 CSS pixel targets for coarse pointers, including existing tabs, Refresh, Stage All and the resize divider; fix hover-only and mouse-only controls as parity work. The divider’s 44 px coarse-pointer hit area sits outside the column edge, never over row actions. Changed-file rows are buttons; Stage and Unstage are always visible with path-specific aria-labels, and status badges have word labels.

The existing Changes, Stashes and Log tabs remain. A header overflow button opens the Git header menu. Put row actions beside, never inside, the item button. The plugin migration owns the overflow mount and branch selector. When opening a file or diff on a narrow screen, hide the overlay as the file tree does (`packages/kollabor-webui/frontend/src/components/code/CodeEditorView.tsx:325`).

Phone over PhoneLink: N/A; the phone does not load plugin code yet.

## Surfaces
Web UI: preserve the sidebar and editor at 1280 and 820 px; at 390 px use the existing 280 px overlay, closed by its title-bar toggle; dialogs fill the available screen. Phone over PhoneLink: unavailable until the phone loads plugin code (`packages/kollabor-webui/frontend/src/plugins/loader.ts:888`); do not claim phone support.

TUI: N/A: no terminal changes. CLI flags, slash commands and pipe mode: N/A. Desktop wrapper: use the same web UI; iOS/Android wrappers: no plugin feature until their host supports it. Agents and hub: no new agent tool or prompt; session daemon operations reach the selected remote computer. Engine and hooks: use the scoped session code bridge; add actions to `kollabor/code_service/git.py`, with no engine-local Git process and no new hook events.

## What people see
Check Out Pull Request; Pull Request Number Or URL; Look Up; Create Worktree; Open Worktree; Stay in Current Workspace; Cancel. Loading: "Loading pull request…" Empty: "Enter a pull request number or URL." Errors: "Could not resolve pull request.", "Pull request does not belong to this repository.", "Worktree already exists.", "Could not create worktree."

Error mapping: `invalid_reference` → "Enter a valid pull request number or URL." `unsupported_repository` → "Pull request does not belong to this repository." `pr_auth_required` → "Sign in with the GitHub CLI on this computer". `pr_head_moved` → "Pull request changed. Look it up again." `path_exists` → "Worktree already exists." `branch_exists` → "Branch name already exists."

## Contract
The shared repository lock is an OS file lock on `<git-common-dir>/kollab-write.lock`, using `kollabor_config.file_lock.locked_file`. Every Git write and editor save inside the repository takes it across sessions and daemons. The plugin spec daemon lane builds it. External Git does not honor it.

POST through the plugin session-code capability to daemon actions `resolve_pr {reference}` and `create_pr_worktree {reference, expectedHead, path, branch}`. Resolve returns `{number, repository, headSha, headRef}`; create returns `{path, branch, headSha}`. The daemon re-resolves and compares SHA at confirmation, validates the PR belongs to the configured repository, fetches its immutable head and creates a fresh branch/worktree without moving existing refs. A partial result must report the exact created path/ref and cleanup instructions; never silently delete data. Parse a number or URL locally and require the URL host and owner/repository to match the configured remote. Resolve the configured github.com remote to owner/repository and pass `-R <owner/repo>` on every `gh` lookup. Run `gh` on the daemon host with the daemon user’s GitHub CLI login; pass validated arguments after `--` to `gh`. Only github.com and remotes covered by that login are supported. Without `gh` or login show "Sign in with the GitHub CLI on this computer". Git fetch uses the daemon user’s credential helper or SSH agent; Kollab does not read, store or send credentials. Tokens never reach the engine or browser. Fetch the confirmed SHA and compare the fetched commit before creating the branch. Checkout uses `-c core.hooksPath=<empty directory>`; test that post-checkout does not run. Create the PR worktree untrusted; #3093 must deliver its folder trust list. Refuse Start Agent until the person trusts the folder through #3093. PR content can include `.kollab/` agents, hooks and settings. Validate SHA with `_commit_id`, branch with `_ref_name`, and paths with the workspace path policy; canonical destination must be under the selected workspace root, its parent must exist, and `lexists` must report the destination absent. Use `--` before path arguments where Git supports it. Add `resolve_pr` to `GIT_READ_ACTIONS` (`kollabor/code_service/git.py`).

Marcode resolves a change request and prepares a worktree (`apps/server/src/git/GitManager.ts:4055`, `packages/contracts/src/git.ts:177`, `packages/contracts/src/git.ts:469`). Port reference resolution and worktree result; the head-moved refusal is this project’s own rule; drop local-checkout mode, automatic setup scripts, implicit reuse and thread coupling.

Network operations use a 60-second timeout; worktree creation uses a 60-second write timeout; reads use `GIT_TIMEOUT` (30 seconds). For partial creation, return a failure envelope with `error` plus `data: {path, branch, headSha}` for confirmed artifacts; unknown fields are null. Refresh Git state after timeout before reporting or retrying.

Reads retain `GIT_TIMEOUT` (30 seconds; `kollabor/code_service/git.py:29`). Keep the existing 512 KiB per-stream limit (`kollabor/code_service/git.py:30`); return an explicit size error on overflow. Paged actions use opaque `cursor`, `limit` capped at 100, `nextCursor`, and `invalid_cursor` for malformed cursors. On timeout send SIGTERM, then SIGKILL after 2 seconds; return `git_timeout`. Never delete `.git/index.lock`. If a later write fails on it, show "Git left a lock file. Remove .git/index.lock if no other Git command is running." On disconnect or timeout the outcome may be unknown: refresh affected state before any manual retry; never automatically retry a write.

Every new action raises `GitRequestError(status, code, message)` on failure. The existing envelope is `{success:false, error:{code,message}, detail:message}`; success is `{success:true, data}` (`kollabor/code_service/git.py:46`, `:53`, `:420`). Reuse `git_failed`, `git_timeout`, `git_output_too_large`, `path_outside_workspace` and the existing read-only refusal where applicable. A `400 unknown_action` hides that feature’s control and shows "Restart this agent to use <Feature>." There is no capability handshake.

New codes: `invalid_reference` (400), `unsupported_repository` (400), `pr_auth_required` (424), `pr_head_moved` (409), `path_exists` (409) and `branch_exists` (409). Preserve created artifacts in the partial failure envelope. Success: "Worktree created." Read-only refusal: "Git is read only for this agent." Head moved: "Pull request changed. Look it up again."

## Configuration
No new setting. New global `plugins.git.enabled`, added by #1673, defaults to true and is changed in Settings > Plugins, subject to #1673 implementing bundled discovery. No new `/config` command or environment variable. Request limits and policy checks are fixed in code to bound resource use and enforce the trust boundary.

## Packaging
Bundled Git plugin (#1673): enabled by default in Settings > Plugins, with its entry at today’s Git location (Owner, 2026-12-20). #1673 must deliver: bundled lifecycle, editor slot, selected workspace and identity, daemon transport, folder boundary, visibility and retention. Git operations remain in the core daemon. The owner chose the plugin so the panel can be disabled.

Generated text, if later added, must use the Utility profile selected in Settings > Providers > Profiles, never a hardcoded model (Owner, 2026-12-20). The existing resolver reads `kollabor.llm.jobs`, resolves Utility and falls back to Default when its primary is empty (`packages/kollabor-ai/src/kollabor_ai/jobs.py:26`, `packages/kollabor-ai/src/kollabor_ai/jobs.py:82`). This feature generates no text.

## Security and privacy
The bundled Git plugin is first-party code in the web UI page; its scoped bridge prevents mistakes, not malicious plugin code. Third-party plugin sandboxing is out of scope. The bridge allows exactly the names in `ACTIONS` and `GIT_READ_ACTIONS` in `kollabor/code_service/git.py`. Add this feature’s actions to those tables only. The bridge also allows the existing file-tree status read; no file writes or terminal access. The browser crosses the authenticated engine-to-session-daemon boundary; validate on the daemon, preserve code enable, read-only and outside-workspace gates (`kollabor/code_service/__init__.py:51`, `kollabor/code_service/settings.py:77`). Use argument arrays, validate refs and paths, do not execute shell text or repository-supplied scripts. The relay can see only transport metadata if the existing encrypted transport provides that guarantee; verify its actual contract before implementation. Git output and diffs may contain secrets. Show them only in this session’s panel; never log them or send them to a model except through confirmed review (spec 20). No redaction is promised. Render repository and remote strings as text, never HTML. Build diff highlighting from text spans, never HTML.

## Scenarios
If the PR belongs to the selected repository and its head is unchanged, then confirmation creates a worktree at that head. If the repository differs or the head changed, then no worktree is created and the person must resolve again.

## Failure modes
1. Invalid reference: show input error.
2. Unsupported provider: report unsupported.
3. Authentication or network failure: preserve input; after timeout the outcome is unknown, refresh state and never automatically retry a write.
4. Head moved: require re-resolution.
5. Existing path or branch: refuse without overwriting.
6. Fetch succeeds but creation fails: report any created ref and cleanup.
7. Policy denies write: explain read-only.

## Decisions
Owner, 2026-12-20: ship this inside the default-on bundled Git plugin at the existing entry; allow disabling it in Settings > Plugins. Owner, 2026-12-20: any generated text uses the Utility profile, so provider choice remains configurable. Remaining behavior in this draft is proposed for review.

## Build plan
The plugin entry is `bundles/plugins/git/web/src/index.tsx`.
#3093 must deliver folder trust checks before this feature can start an agent.
Step 0: mockup approved by the owner before any code.
Follow the shared order in `docs/specs/git-plugin.md`: #3065, #1673, then features by priority score. Only one lane at a time owns `kollabor/code_service/git.py`; each starts from the merged preceding lane. The daemon lane adds its actions to `ACTIONS` and `GIT_READ_ACTIONS` as applicable and owns its read-only gate additions in `kollabor/code_service/__init__.py`.
1. Prerequisite #1673 host contracts: `packages/kollabor-webui/frontend/src/plugins/sdk.ts`, `packages/kollabor-webui/frontend/src/plugins/surfaces.tsx`, `packages/kollabor-webui/frontend/src/components/code/CodeEditorView.tsx`; deliver the named host contracts, then hand off.
2. Daemon: `kollabor/code_service/git.py`, `tests/unit/test_issue_<N>_pr_worktree.py`; waits on host transport and the preceding daemon lane; shared daemon files have one owner at a time.
3. Plugin UI: `bundles/plugins/git/web/src/pr-worktree.tsx`, `packages/kollabor-webui/frontend/tests/pr-worktree-<N>.test.tsx`; waits on contract and preceding plugin UI lanes that own shared files.
4. Docs: `docs/features/code-shell.md`, `changes/<N>.added.md`; waits on final labels.

## Test plan
Red-first: `tests/unit/test_issue_<N>_pr_worktree.py` checks URL matching, stale SHA, collisions, policy, partial failures and a non-running post-checkout hook; `packages/kollabor-webui/frontend/tests/pr-worktree-<N>.test.tsx` checks confirmation, error recovery and stale responses.

Run each new or changed required-suite Python test file 20 times; any non-quarantined failure blocks the PR. Test with isolated repositories and no network. Create and run a feature JSON test in `tests/tmux/specs/` for startup and plugin lifecycle (`CLAUDE.md:258`); browser proof covers the web UI. Live proof: exercise the desktop web UI at 1280, 820 and 390 px, local and remote daemon, with the plugin enabled and disabled; include screenshots and accessibility checks; an independent vision reviewer checks screenshots at 1280, 820 and 390 px, and the UI is held if none is available; phone proof is blocked until plugin loading exists. Sweep retained editor tabs, workspace changes, hidden polling and read-only policy.

## Measuring success
In a desktop fixture run, at least 9 of 10 valid PR checkouts produce a distinct worktree at the confirmed SHA without altering the original checkout; record attempts and Git state.

## Docs, site and changelog
Update `docs/features/code-shell.md`, the relevant `docs/reference/agent-guide/` page, and in-app Learn/help. README and CLAUDE.md: update only if their described behavior changes. What's New: add the user-facing change. kollabor.ai landing page, docs, screenshots and demo video: update the Git material if it depicts the changed screen. Add `changes/<N>.added.md`; do not edit the consolidated changelog.

## Open questions
Child issue number and corresponding test and changelog filenames must be assigned before implementation.
