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
Open Switch Branch and search. Each result shows branch, last commit subject and short hash, author, date, and ahead/behind relative to its upstream; unavailable values say Unknown. Choose a branch. If the tree is dirty, offer Stash And Switch or Cancel; explain that the stash remains on the original branch and is not automatically applied. Include staged, unstaged and untracked changes; refuse unresolved conflicts. Remote selection creates a local tracking branch only after confirmation and checks for name collisions.

Desktop: one request for the first search page, one per later page or debounced query; one request for switch or stash-and-switch, then one status refresh. Page ≤128 KiB and 50 entries. No network fetch. Existing status poll runs once per five seconds when visible; branch polling runs only while its menu is open (`packages/kollabor-webui/frontend/src/components/code/git/branch-selector.tsx:226`). Stop both when hidden.

Keyboard: all controls reachable by Tab and operable with Enter or Space; Escape closes dialogs and returns focus. Screen readers receive named controls, live loading/errors and expanded state. Touch targets are at least 44 x 44 CSS pixels where touch is supported.

## Surfaces
Web UI: preserve the sidebar and editor at 1280 and 820 px; at 390 px use a full-width, scrollable panel with no clipped controls. Phone over PhoneLink: unavailable until the phone loads plugin code (`packages/kollabor-webui/frontend/src/plugins/loader.ts:888`); do not claim phone support.

TUI: N/A: no terminal changes. CLI flags, slash commands and pipe mode: N/A. Desktop wrapper: use the same web UI; iOS/Android wrappers: no plugin feature until their host supports it. Agents and hub: no new agent tool or prompt; session daemon operations reach the selected remote computer. Engine and hooks: extend session code forwarding; emit no new hook events.

## What people see
Switch Branch; Search Branches; Local Branches; Remote Branches; Last Commit; Author; Date; Ahead; Behind; Unknown; Stash And Switch; Cancel. Loading: "Loading Branches…" Empty: "No Matching Branches." Errors: "Could Not Load Branches.", "Could Not Stash Changes.", "Stash Created But Branch Was Not Switched.", "Branch Is Already Checked Out.", "Resolve Conflicts Before Switching."

## Contract
Extend `list_branches {query, cursor, limit}` to return `{branches:[{name, isRemote, isCurrent, tracking, lastCommit, subject, author, date, ahead, behind}], nextCursor}` with nullable unknown counts. Search and paginate on the daemon, no network fetch; remote means locally known tracking refs. Add `stash_and_switch {target, expectedHead}`: under repository lock recheck HEAD, full worktree status and policy, create a uniquely identified stash including untracked changes, then switch; return `{stashCommit, current, switched}` even on partial failure. Preserve staged content in the stash; no auto-apply. Never delete the stash after a failed switch.

Marcode’s ref contract supports query, kind and cursor (`packages/contracts/src/git.ts:149`) and the driver reads current branch separately from its snapshot (`apps/server/src/vcs/GitVcsDriverCore.ts:6734`). Port bounded search and fresh current-ref handling; drop its cache machinery unless needed and its RPC transport. Metadata and stash-and-switch require additional work. Marcode paths are relative to its repository root.

## Configuration
No new setting. Existing global `plugins.git.enabled` defaults to true and is changed in Settings > Plugins, subject to #1673 implementing bundled discovery. No new `/config` command or environment variable. Request limits and policy checks are fixed in code to bound resource use and enforce the trust boundary.

## Packaging
Bundled Git plugin (#1673): enabled by default in Settings > Plugins, with its entry at today’s Git location (Owner, 2026-12-20). It depends on PLUGIN-GAPS.md gaps 1–3 and 5–8: bundled lifecycle, editor slot, selected workspace/identity, daemon transport, folder boundary, visibility and retention. Gap 4 (editor operations) is also required where an editor tab is opened. Plugin-owned daemon dispatch is required if the backend moves; a local engine Git process cannot serve remote sessions. The owner chose the plugin so the panel can be disabled.

Generated text, if later added, must use the Utility profile selected in Settings > Providers > Profiles, never a hardcoded model (Owner, 2026-12-20). The existing resolver reads `kollabor.llm.jobs`, resolves Utility and falls back to Default when its primary is empty (`packages/kollabor-ai/src/kollabor_ai/jobs.py:26`, `packages/kollabor-ai/src/kollabor_ai/jobs.py:82`). This feature generates no text.

## Security and privacy
The browser crosses the authenticated engine-to-session-daemon boundary; validate on the daemon, preserve code enable, read-only and outside-workspace gates (`kollabor/code_service/__init__.py:51`, `kollabor/code_service/settings.py:77`). Use argument arrays, validate refs and paths, do not execute shell text or repository-supplied scripts. The relay can see only transport metadata if the existing encrypted transport provides that guarantee; verify its actual contract before implementation. No secret is returned to the UI or written to logs.

## Scenarios
If the tree is clean and a branch is available, then switching needs no stash. If the tree is dirty and the person confirms Stash And Switch, then changes are stashed before switching; if switching fails, the stash remains and its identity is shown.

## Failure modes
1. No upstream: show Unknown.
2. Invalid or missing ref: reject.
3. Branch checked out elsewhere: refuse.
4. Unmerged files: refuse stash and switch.
5. Stash succeeds but switch fails: show stash identity and retain it.
6. Stale HEAD: abort and refresh.
7. Remote branch local name collision: ask for a different name.
8. Read-only policy: allow listing, reject writes.

## Decisions
Owner, 2026-12-20: ship this inside the default-on bundled Git plugin at the existing entry; allow disabling it in Settings > Plugins. Owner, 2026-12-20: any generated text uses the Utility profile, so provider choice remains configurable. Remaining behavior in this draft is proposed for review.

## Build plan
1. #1673 host: `packages/kollabor-webui/frontend/src/plugins/sdk.ts`, `packages/kollabor-webui/frontend/src/plugins/surfaces.tsx`, `packages/kollabor-webui/frontend/src/components/code/CodeEditorView.tsx`; delivers transport and visibility.
2. Daemon: `kollabor/code_service/git.py`, `tests/unit/test_issue_<N>_branch_switch.py`; waits on transport.
3. Plugin UI: `bundles/plugins/git/web/src/branch-selector.tsx`, `packages/kollabor-webui/frontend/tests/branch-switch-<N>.test.tsx`; waits on contract.
4. Docs: `docs/features/code-shell.md`, `changes/<N>.added.md`; waits on final labels.

## Test plan
Red-first: `tests/unit/test_issue_<N>_branch_switch.py` covers pagination, absent upstream, untracked files, conflicts, races and partial failure; `packages/kollabor-webui/frontend/tests/branch-switch-<N>.test.tsx` covers search, metadata, confirmation and hidden polling.

Run each new or changed required-suite Python test file 20 times; any non-quarantined failure blocks the PR. Test with isolated repositories and no network. Tmux: N/A: no TUI change. Live proof: exercise the desktop web UI at 1280, 820 and 390 px, local and remote daemon, with the plugin enabled and disabled; phone proof is blocked until plugin loading exists. Sweep retained editor tabs, workspace changes, hidden polling and read-only policy.

## Measuring success
Kollab has no usage telemetry yet (#421), so success is measured on fixtures, not counted in the field. A scripted desktop browser run on a fixture with 500 local and remote branches: search finds a named branch in one request, details match `git for-each-ref`, and Stash And Switch with staged, unstaged and untracked changes leaves all of them in one named stash and lands on the target branch. Target 20 of 20.

## Docs, site and changelog
Update the Git feature page in `docs/`, the relevant `docs/reference/agent-guide/` page, and in-app Learn/help. README and CLAUDE.md: update only if their described behavior changes. What's New: add the user-facing change. kollabor.ai landing page, docs, screenshots and demo video: update the Git material if it depicts the changed screen. Add `changes/<N>.added.md`; do not edit the consolidated changelog.

## Open questions
None.
