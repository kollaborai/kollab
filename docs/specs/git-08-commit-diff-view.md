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
Open a commit from Log. See its metadata and file list; expand a file to load its diff. Choose Unified or Side By Side and toggle Wrap Lines. Collapse files independently. On narrow screens side-by-side has horizontal scrolling and an accessible Unified option. Remember choices only while the tab is open.

Desktop: one request to open the file list, then one per expanded file; no serial requests before the list. Each file response ≤1024 KiB; list page ≤128 KiB and 100 files. No diff polling. Existing status polling is one request per five seconds while visible (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:304`).

Keyboard: all controls reachable by Tab and operable with Enter or Space; Escape closes dialogs and returns focus. Screen readers receive named controls, live loading/errors and expanded state. Touch targets are at least 44 x 44 CSS pixels where touch is supported.

## Surfaces
Web UI: preserve the sidebar and editor at 1280 and 820 px; at 390 px use a full-width, scrollable panel with no clipped controls. Phone over PhoneLink: unavailable until the phone loads plugin code (`packages/kollabor-webui/frontend/src/plugins/loader.ts:888`); do not claim phone support.

TUI: N/A: no terminal changes. CLI flags, slash commands and pipe mode: N/A. Desktop wrapper: use the same web UI; iOS/Android wrappers: no plugin feature until their host supports it. Agents and hub: no new agent tool or prompt; session daemon operations reach the selected remote computer. Engine and hooks: extend session code forwarding; emit no new hook events.

## What people see
Changed Files; Expand File; Collapse File; Unified; Side By Side; Wrap Lines. Loading: "Loading Commit…" and "Loading File Diff…" Empty: "No Changed Files." Errors: "Could Not Load Commit.", "Could Not Load File Diff.", "Diff Is Too Large To Display.", "Binary File Cannot Be Displayed."

## Contract
Use plugin session-code POST actions `commit_files {commitHash, cursor}` -> `{files:[{path, oldPath, status, binary}], nextCursor}` and `commit_file_diff {commitHash, path, oldPath}` -> `{oldText, newText, binary}`. Validate immutable commit IDs and literal paths; expose read-only editor-host callback for a structured virtual commit tab (gap 4), retain pane/session/epoch fences. Explicitly handle root and merge commits using the first parent; expose that choice in the tab. Bound each text response and report binary or oversized files; preserve renames, deletions and empty files.

No verified Marcode equivalent was found for this exact view; no port is assumed. Marcode paths are relative to its repository root.

## Configuration
No new setting. Existing global `plugins.git.enabled` defaults to true and is changed in Settings > Plugins, subject to #1673 implementing bundled discovery. No new `/config` command or environment variable. Request limits and policy checks are fixed in code to bound resource use and enforce the trust boundary.

## Packaging
Bundled Git plugin (#1673): enabled by default in Settings > Plugins, with its entry at today’s Git location (Owner, 2026-12-20). It depends on PLUGIN-GAPS.md gaps 1–3 and 5–8: bundled lifecycle, editor slot, selected workspace/identity, daemon transport, folder boundary, visibility and retention. Gap 4 (editor operations) is also required where an editor tab is opened. Plugin-owned daemon dispatch is required if the backend moves; a local engine Git process cannot serve remote sessions. The owner chose the plugin so the panel can be disabled.

Generated text, if later added, must use the Utility profile selected in Settings > Providers > Profiles, never a hardcoded model (Owner, 2026-12-20). The existing resolver reads `kollabor.llm.jobs`, resolves Utility and falls back to Default when its primary is empty (`packages/kollabor-ai/src/kollabor_ai/jobs.py:26`, `packages/kollabor-ai/src/kollabor_ai/jobs.py:82`). This feature generates no text.

## Security and privacy
The browser crosses the authenticated engine-to-session-daemon boundary; validate on the daemon, preserve code enable, read-only and outside-workspace gates (`kollabor/code_service/__init__.py:51`, `kollabor/code_service/settings.py:77`). Use argument arrays, validate refs and paths, do not execute shell text or repository-supplied scripts. The relay can see only transport metadata if the existing encrypted transport provides that guarantee; verify its actual contract before implementation. No secret is returned to the UI or written to logs.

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
1. #1673 editor callback: `packages/kollabor-webui/frontend/src/plugins/sdk.ts`, `packages/kollabor-webui/frontend/src/plugins/surfaces.tsx`, `packages/kollabor-webui/frontend/src/components/code/CodeEditorView.tsx`; delivers structured read-only virtual tab.
2. Daemon: `kollabor/code_service/git.py`, `tests/unit/test_issue_<N>_commit_diff.py`; waits on contract.
3. Plugin UI: `bundles/plugins/git/web/src/commit-diff.tsx`, `packages/kollabor-webui/frontend/tests/commit-diff-<N>.test.tsx`; waits on editor callback and daemon.
4. Docs: `docs/features/code-shell.md`, `changes/<N>.added.md`; waits on final controls.

## Test plan
Red-first: `tests/unit/test_issue_<N>_commit_diff.py` covers root, merge, rename, binary, size and path validation; `packages/kollabor-webui/frontend/tests/commit-diff-<N>.test.tsx` covers expansion, layout, wrapping and stale loads.

Run each new or changed required-suite Python test file 20 times; any non-quarantined failure blocks the PR. Test with isolated repositories and no network. Tmux: N/A: no TUI change. Live proof: exercise the desktop web UI at 1280, 820 and 390 px, local and remote daemon, with the plugin enabled and disabled; phone proof is blocked until plugin loading exists. Sweep retained editor tabs, workspace changes, hidden polling and read-only policy.

## Measuring success
Kollab has no usage telemetry yet (#421), so success is measured on fixtures, not counted in the field. A scripted desktop browser run over a fixture set (rename, delete, binary, empty file, merge commit, root commit, a 3,000-line file): every changed file appears once, expands to the right diff, and unified and side-by-side views show identical hunks. Target all fixtures passing at 1280, 820 and 390 px.

## Docs, site and changelog
Update the Git feature page in `docs/`, the relevant `docs/reference/agent-guide/` page, and in-app Learn/help. README and CLAUDE.md: update only if their described behavior changes. What's New: add the user-facing change. kollabor.ai landing page, docs, screenshots and demo video: update the Git material if it depicts the changed screen. Add `changes/<N>.added.md`; do not edit the consolidated changelog.

## Open questions
None.
