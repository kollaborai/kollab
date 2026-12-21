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
Select Preview on a stash, inspect changed files and expand diffs, then choose Apply, Pop or Cancel. Apply retains the stash. Pop applies and drops only after a clean apply; on conflict or failed drop retain the stash and report the result. Refresh the list after a mutation.

Desktop: one request to load preview after selecting a stash; one mutation request and one list refresh after Apply or Pop. Response ≤1024 KiB; report oversized preview. No preview polling; existing visible status and stash polls continue and stop when hidden (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:304`, `packages/kollabor-webui/frontend/src/components/code/git/stash-selector.tsx:869`).

Keyboard: all controls reachable by Tab and operable with Enter or Space; Escape closes dialogs and returns focus. Screen readers receive named controls, live loading/errors and expanded state. Touch targets are at least 44 x 44 CSS pixels where touch is supported.

## Surfaces
Web UI: preserve the sidebar and editor at 1280 and 820 px; at 390 px use a full-width, scrollable panel with no clipped controls. Phone over PhoneLink: unavailable until the phone loads plugin code (`packages/kollabor-webui/frontend/src/plugins/loader.ts:888`); do not claim phone support.

TUI: N/A: no terminal changes. CLI flags, slash commands and pipe mode: N/A. Desktop wrapper: use the same web UI; iOS/Android wrappers: no plugin feature until their host supports it. Agents and hub: no new agent tool or prompt; session daemon operations reach the selected remote computer. Engine and hooks: extend session code forwarding; emit no new hook events.

## What people see
Preview; Changed Files; Apply; Pop; Cancel. Loading: "Loading Stash Preview…" Empty: "No Changed Files." Errors: "Stash No Longer Exists.", "Could Not Load Stash Preview.", "Could Not Apply Stash.", "Stash Applied But Could Not Be Removed.", "Resolve Conflicts; Stash Was Kept."

## Contract
Extend `show_stash` to accept immutable `stashCommit`, resolve membership as in `_named_stash` (`kollabor/code_service/git.py:683`), and return `{stashCommit, files:[{path, status, binary}], diff, truncated}` including tracked and untracked stash content. Reject oversized previews explicitly; do not silently omit untracked files. Add `pop_stash {stashCommit}`: serialize by repository, resolve identity, apply, and only on clean success re-resolve and drop that exact stash entry; never drop a different index. Return `{applied, dropped, conflicts}` and distinguish drop failure. Use existing editor callback if opening read-only patch.

No verified Marcode equivalent was found for this exact preview; no port is assumed. Marcode paths are relative to its repository root.

## Configuration
No new setting. Existing global `plugins.git.enabled` defaults to true and is changed in Settings > Plugins, subject to #1673 implementing bundled discovery. No new `/config` command or environment variable. Request limits and policy checks are fixed in code to bound resource use and enforce the trust boundary.

## Packaging
Bundled Git plugin (#1673): enabled by default in Settings > Plugins, with its entry at today’s Git location (Owner, 2026-12-20). It depends on PLUGIN-GAPS.md gaps 1–3 and 5–8: bundled lifecycle, editor slot, selected workspace/identity, daemon transport, folder boundary, visibility and retention. Gap 4 (editor operations) is also required where an editor tab is opened. Plugin-owned daemon dispatch is required if the backend moves; a local engine Git process cannot serve remote sessions. The owner chose the plugin so the panel can be disabled.

Generated text, if later added, must use the Utility profile selected in Settings > Providers > Profiles, never a hardcoded model (Owner, 2026-12-20). The existing resolver reads `kollabor.llm.jobs`, resolves Utility and falls back to Default when its primary is empty (`packages/kollabor-ai/src/kollabor_ai/jobs.py:26`, `packages/kollabor-ai/src/kollabor_ai/jobs.py:82`). This feature generates no text.

## Security and privacy
The browser crosses the authenticated engine-to-session-daemon boundary; validate on the daemon, preserve code enable, read-only and outside-workspace gates (`kollabor/code_service/__init__.py:51`, `kollabor/code_service/settings.py:77`). Use argument arrays, validate refs and paths, do not execute shell text or repository-supplied scripts. The relay can see only transport metadata if the existing encrypted transport provides that guarantee; verify its actual contract before implementation. No secret is returned to the UI or written to logs.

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
1. #1673 host: `packages/kollabor-webui/frontend/src/plugins/sdk.ts`, `packages/kollabor-webui/frontend/src/plugins/surfaces.tsx`, `packages/kollabor-webui/frontend/src/components/code/CodeEditorView.tsx`; delivers transport and editor operations.
2. Daemon: `kollabor/code_service/git.py`, `tests/unit/test_issue_<N>_stash_preview.py`; waits on transport.
3. Plugin UI: `bundles/plugins/git/web/src/stash-preview.tsx`, `packages/kollabor-webui/frontend/tests/stash-preview-<N>.test.tsx`; waits on contract.
4. Docs: `docs/features/code-shell.md`, `changes/<N>.added.md`; waits on UI.

## Test plan
Red-first: `tests/unit/test_issue_<N>_stash_preview.py` covers untracked and binary content, shifted index, conflict, drop failure and policy; `packages/kollabor-webui/frontend/tests/stash-preview-<N>.test.tsx` covers preview and Apply/Pop outcomes.

Run each new or changed required-suite Python test file 20 times; any non-quarantined failure blocks the PR. Test with isolated repositories and no network. Tmux: N/A: no TUI change. Live proof: exercise the desktop web UI at 1280, 820 and 390 px, local and remote daemon, with the plugin enabled and disabled; phone proof is blocked until plugin loading exists. Sweep retained editor tabs, workspace changes, hidden polling and read-only policy.

## Measuring success
Kollab has no usage telemetry yet (#421), so success is measured on fixtures, not counted in the field. A scripted desktop browser run over fixture stashes (tracked, staged, untracked, binary, oversized): the preview lists every file `git stash show --include-untracked --name-status` lists, Apply keeps the stash, Pop drops exactly that stash only on clean apply, and a conflicting Pop keeps it. Target all fixtures passing, repeated 20 times.

## Docs, site and changelog
Update the Git feature page in `docs/`, the relevant `docs/reference/agent-guide/` page, and in-app Learn/help. README and CLAUDE.md: update only if their described behavior changes. What's New: add the user-facing change. kollabor.ai landing page, docs, screenshots and demo video: update the Git material if it depicts the changed screen. Add `changes/<N>.added.md`; do not edit the consolidated changelog.

## Open questions
None.
