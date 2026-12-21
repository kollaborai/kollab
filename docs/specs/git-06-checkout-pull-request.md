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
Choose Check Out Pull Request, enter a number or URL, review repository, PR number, head SHA, branch and destination, then confirm Create Worktree. On success select Open Worktree or stay in the current workspace. A URL must identify the selected repository; a number uses its configured remote. Resolve and fetch only after the user submits. Show a loading state until resolution completes.

Desktop budget after panel is visible: one request to resolve, then one request after confirmation to create; open is local UI navigation. Each response ≤64 KiB, enforced; oversized data errors. Existing visible status poll is one request per five seconds; no PR polling, and hidden panel stops its polling (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:304`).

Keyboard: all controls reachable by Tab and operable with Enter or Space; Escape closes dialogs and returns focus. Screen readers receive named controls, live loading/errors and expanded state. Touch targets are at least 44 x 44 CSS pixels where touch is supported.

## Surfaces
Web UI: preserve the sidebar and editor at 1280 and 820 px; at 390 px use a full-width, scrollable panel with no clipped controls. Phone over PhoneLink: unavailable until the phone loads plugin code (`packages/kollabor-webui/frontend/src/plugins/loader.ts:888`); do not claim phone support.

TUI: N/A: no terminal changes. CLI flags, slash commands and pipe mode: N/A. Desktop wrapper: use the same web UI; iOS/Android wrappers: no plugin feature until their host supports it. Agents and hub: no new agent tool or prompt; session daemon operations reach the selected remote computer. Engine and hooks: extend session code forwarding; emit no new hook events.

## What people see
Check Out Pull Request; Pull Request Number Or URL; Resolve; Create Worktree; Open Worktree; Cancel. Loading: "Loading Pull Request…" Empty: "Enter A Pull Request Number Or URL." Errors: "Could Not Resolve Pull Request.", "Pull Request Does Not Belong To This Repository.", "Worktree Already Exists.", "Could Not Create Worktree."

## Contract
POST through the plugin session-code capability to daemon actions `resolve_pr {reference}` and `create_pr_worktree {reference, expectedHead, path, branch}`. Resolve returns `{number, repository, headSha, headRef}`; create returns `{path, branch, headSha}`. The daemon re-resolves and compares SHA at confirmation, validates the PR belongs to the configured repository, fetches its immutable head and creates a fresh branch/worktree without moving existing refs. A partial result must report the exact created path/ref and cleanup instructions; never silently delete data. Provider credentials stay in the daemon’s established credential mechanism. Support configured GitHub repositories first; other providers return a clear unsupported error.

Marcode resolves a change request and prepares a worktree (`apps/server/src/git/GitManager.ts:4055`, `packages/contracts/src/git.ts:177`, `packages/contracts/src/git.ts:469`). Port reference resolution, verified head and worktree result; drop local-checkout mode, automatic setup scripts, implicit reuse and thread coupling. Marcode paths are relative to its repository root.

## Configuration
No new setting. Existing global `plugins.git.enabled` defaults to true and is changed in Settings > Plugins, subject to #1673 implementing bundled discovery. No new `/config` command or environment variable. Request limits and policy checks are fixed in code to bound resource use and enforce the trust boundary.

## Packaging
Bundled Git plugin (#1673): enabled by default in Settings > Plugins, with its entry at today’s Git location (Owner, 2026-12-20). It depends on PLUGIN-GAPS.md gaps 1–3 and 5–8: bundled lifecycle, editor slot, selected workspace/identity, daemon transport, folder boundary, visibility and retention. Gap 4 (editor operations) is also required where an editor tab is opened. Plugin-owned daemon dispatch is required if the backend moves; a local engine Git process cannot serve remote sessions. The owner chose the plugin so the panel can be disabled.

Generated text, if later added, must use the Utility profile selected in Settings > Providers > Profiles, never a hardcoded model (Owner, 2026-12-20). The existing resolver reads `kollabor.llm.jobs`, resolves Utility and falls back to Default when its primary is empty (`packages/kollabor-ai/src/kollabor_ai/jobs.py:26`, `packages/kollabor-ai/src/kollabor_ai/jobs.py:82`). This feature generates no text.

## Security and privacy
The browser crosses the authenticated engine-to-session-daemon boundary; validate on the daemon, preserve code enable, read-only and outside-workspace gates (`kollabor/code_service/__init__.py:51`, `kollabor/code_service/settings.py:77`). Use argument arrays, validate refs and paths, do not execute shell text or repository-supplied scripts. The relay can see only transport metadata if the existing encrypted transport provides that guarantee; verify its actual contract before implementation. No secret is returned to the UI or written to logs.

## Scenarios
If the PR belongs to the selected repository and its head is unchanged, then confirmation creates a worktree at that head. If the repository differs or the head changed, then no worktree is created and the person must resolve again.

## Failure modes
1. Invalid reference: show input error.
2. Unsupported provider: report unsupported.
3. Authentication or network failure: preserve input and retry.
4. Head moved: require re-resolution.
5. Existing path or branch: refuse without overwriting.
6. Fetch succeeds but creation fails: report any created ref and cleanup.
7. Policy denies write: explain read-only.

## Decisions
Owner, 2026-12-20: ship this inside the default-on bundled Git plugin at the existing entry; allow disabling it in Settings > Plugins. Owner, 2026-12-20: any generated text uses the Utility profile, so provider choice remains configurable. Remaining behavior in this draft is proposed for review.

## Build plan
1. Prerequisite #1673 host contracts: `packages/kollabor-webui/frontend/src/plugins/sdk.ts`, `packages/kollabor-webui/frontend/src/plugins/surfaces.tsx`, `packages/kollabor-webui/frontend/src/components/code/CodeEditorView.tsx`; deliver gaps, then hand off.
2. Daemon: `kollabor/code_service/git.py`, `tests/unit/test_issue_<N>_pr_worktree.py`; waits on host transport.
3. Plugin UI: `bundles/plugins/git/web/src/pr-worktree.tsx`, `packages/kollabor-webui/frontend/tests/pr-worktree-<N>.test.tsx`; waits on contract.
4. Docs: `docs/features/code-shell.md`, `changes/<N>.added.md`; waits on final labels.

## Test plan
Red-first: `tests/unit/test_issue_<N>_pr_worktree.py` checks URL matching, stale SHA, collisions, policy and partial failures; `packages/kollabor-webui/frontend/tests/pr-worktree-<N>.test.tsx` checks confirmation, error recovery and stale responses.

Run each new or changed required-suite Python test file 20 times; any non-quarantined failure blocks the PR. Test with isolated repositories and no network. Tmux: N/A: no TUI change. Live proof: exercise the desktop web UI at 1280, 820 and 390 px, local and remote daemon, with the plugin enabled and disabled; phone proof is blocked until plugin loading exists. Sweep retained editor tabs, workspace changes, hidden polling and read-only policy.

## Measuring success
In a desktop usability run, at least 9 of 10 valid PR checkouts produce a distinct worktree at the confirmed SHA without altering the original checkout; record attempts and Git state.

## Docs, site and changelog
Update the Git feature page in `docs/`, the relevant `docs/reference/agent-guide/` page, and in-app Learn/help. README and CLAUDE.md: update only if their described behavior changes. What's New: add the user-facing change. kollabor.ai landing page, docs, screenshots and demo video: update the Git material if it depicts the changed screen. Add `changes/<N>.added.md`; do not edit the consolidated changelog.

## Open questions
None.
