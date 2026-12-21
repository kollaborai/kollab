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
Open Worktrees, see paths, branches, dirty state and agent assignments. Choose Create Worktree, pick an agent, base ref, new branch and destination, then confirm. Switch opens the worktree as the selected editor workspace, without moving running processes. Remove requires a confirmation and refuses dirty, active or assigned worktrees until the person resolves the condition.

Desktop: one list request on opening; one request per create, switch or confirmed remove, followed by one list refresh. Each response ≤128 KiB; paginate beyond 100 rows. No manager polling; existing status poll runs once per five seconds only when visible (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:304`).

Keyboard: all controls reachable by Tab and operable with Enter or Space; Escape closes dialogs and returns focus. Screen readers receive named controls, live loading/errors and expanded state. Touch targets are at least 44 x 44 CSS pixels where touch is supported.

## Surfaces
Web UI: preserve the sidebar and editor at 1280 and 820 px; at 390 px use a full-width, scrollable panel with no clipped controls. Phone over PhoneLink: unavailable until the phone loads plugin code (`packages/kollabor-webui/frontend/src/plugins/loader.ts:888`); do not claim phone support.

TUI: N/A: no terminal changes. CLI flags, slash commands and pipe mode: N/A. Desktop wrapper: use the same web UI; iOS/Android wrappers: no plugin feature until their host supports it. Agents and hub: no new agent tool or prompt; session daemon operations reach the selected remote computer. Engine and hooks: extend session code forwarding; emit no new hook events.

## What people see
Worktrees; Create Worktree; Agent; Base Branch; New Branch; Folder; Switch; Remove; Cancel. Loading: "Loading Worktrees…" Empty: "No Linked Worktrees." Errors: "Could Not Load Worktrees.", "Worktree Has Changes.", "Worktree Is In Use.", "Could Not Create Worktree.", "Could Not Remove Worktree."

## Contract
Daemon actions `list_worktrees`, `create_worktree {agentId, baseRef, branch, path}`, `switch_worktree {path}`, `remove_worktree {path, expectedHead}`. List returns `{worktrees:[{path, branch, head, dirty, agentId, inUse}]}`. Persist assignment atomically in project-scoped plugin state keyed by repository identity and agent ID, with at most one live assignment per agent and one agent per worktree; reconcile externally removed worktrees explicitly. Switch validates then returns a folder for the existing editor picker; it does not alter an agent cwd. Remove rechecks canonical registered path, ownership, dirty/untracked state, assignment and active use immediately before Git removal; never force or delete a branch. Guard concurrent create/remove with a repository lock. Define project state location during implementation using the established plugin settings service.

Marcode contracts define create/remove (`packages/contracts/src/git.ts:162`, `packages/contracts/src/git.ts:185`), and its driver validates refs and resolves the removal path (`apps/server/src/vcs/GitVcsDriverCore.ts:7269`, `apps/server/src/vcs/GitVcsDriverCore.ts:8053`). Port validated add/remove and explicit results; drop force removal and automatic cleanup. Agent assignment is new. Marcode paths are relative to its repository root.

## Configuration
No new setting. Existing global `plugins.git.enabled` defaults to true and is changed in Settings > Plugins, subject to #1673 implementing bundled discovery. No new `/config` command or environment variable. Request limits and policy checks are fixed in code to bound resource use and enforce the trust boundary.

## Packaging
Bundled Git plugin (#1673): enabled by default in Settings > Plugins, with its entry at today’s Git location (Owner, 2026-12-20). It depends on PLUGIN-GAPS.md gaps 1–3 and 5–8: bundled lifecycle, editor slot, selected workspace/identity, daemon transport, folder boundary, visibility and retention. Gap 4 (editor operations) is also required where an editor tab is opened. Plugin-owned daemon dispatch is required if the backend moves; a local engine Git process cannot serve remote sessions. The owner chose the plugin so the panel can be disabled.

Generated text, if later added, must use the Utility profile selected in Settings > Providers > Profiles, never a hardcoded model (Owner, 2026-12-20). The existing resolver reads `kollabor.llm.jobs`, resolves Utility and falls back to Default when its primary is empty (`packages/kollabor-ai/src/kollabor_ai/jobs.py:26`, `packages/kollabor-ai/src/kollabor_ai/jobs.py:82`). This feature generates no text.

## Security and privacy
The browser crosses the authenticated engine-to-session-daemon boundary; validate on the daemon, preserve code enable, read-only and outside-workspace gates (`kollabor/code_service/__init__.py:51`, `kollabor/code_service/settings.py:77`). Use argument arrays, validate refs and paths, do not execute shell text or repository-supplied scripts. The relay can see only transport metadata if the existing encrypted transport provides that guarantee; verify its actual contract before implementation. No secret is returned to the UI or written to logs.

## Scenarios
If an agent has no assignment and the path and branch are free, then creation assigns its new worktree. If an agent already has a worktree or the target is in use, then no second assignment or removal occurs.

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
1. #1673 host prerequisite: `packages/kollabor-webui/frontend/src/plugins/sdk.ts`, `packages/kollabor-webui/frontend/src/plugins/surfaces.tsx`, `packages/kollabor-webui/frontend/src/components/code/CodeEditorView.tsx`; deliver editor slot, selected workspace and transport.
2. Daemon and assignment: `kollabor/code_service/git.py`, `kollabor/code_service/worktrees.py`, `tests/unit/test_issue_<N>_worktrees.py`; waits on transport and agent identity contract.
3. Plugin UI: `bundles/plugins/git/web/src/worktrees.tsx`, `packages/kollabor-webui/frontend/tests/worktrees-<N>.test.tsx`; waits on contract.
4. Docs: `docs/features/code-shell.md`, `changes/<N>.added.md`; waits on final UI.

## Test plan
Red-first: `tests/unit/test_issue_<N>_worktrees.py` covers assignment races, path validation, dirty and active refusal and partial failures; `packages/kollabor-webui/frontend/tests/worktrees-<N>.test.tsx` covers switch and removal confirmation.

Run each new or changed required-suite Python test file 20 times; any non-quarantined failure blocks the PR. Test with isolated repositories and no network. Tmux: N/A: no TUI change. Live proof: exercise the desktop web UI at 1280, 820 and 390 px, local and remote daemon, with the plugin enabled and disabled; phone proof is blocked until plugin loading exists. Sweep retained editor tabs, workspace changes, hidden polling and read-only policy.

## Measuring success
In desktop trials, 10 of 10 clean create/switch/remove journeys preserve all other worktrees; record Git state before and after.

## Docs, site and changelog
Update the Git feature page in `docs/`, the relevant `docs/reference/agent-guide/` page, and in-app Learn/help. README and CLAUDE.md: update only if their described behavior changes. What's New: add the user-facing change. kollabor.ai landing page, docs, screenshots and demo video: update the Git material if it depicts the changed screen. Add `changes/<N>.added.md`; do not edit the consolidated changelog.

## Open questions
None.
