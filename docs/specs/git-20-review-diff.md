# feat(webui): send a diff to an agent for review

Issue: parent #3068 (own issue filed after review)  
Status: Draft  
Owner: Web UI  
Priority score: 3 | Blocks go-live: no

## Problem
The panel opens working-tree and commit diffs in the editor (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:369`, `packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:390`); no review handoff is established there. Frequency is unknown; assume users sometimes request a review.

## Goal and non-goals
Send a selected working-tree or commit diff to the current chat for review after an explicit preview and confirmation. Non-goals: automatic code changes, pull-request review guides, background submission or model-specific prompts.

## Value and priority
| Factor | Scale | Score | Why |
|---|---|---:|---|
| Value | 1–5 | 4 | Provides the stated workflow. |
| Reach | 1–5 | 3 | Estimated from the likely frequency; not measured. |
| Confidence | 1–3 | 1 | Based on code inspection, not user measurement. |
| Effort | 1, 2, 3, 5, 8 | 3 | Estimate includes plugin and host integration. |
| Upkeep | 0–2 | 1 | Git behavior and integration need ongoing care. |

Priority score = 4 x 3 x 1 / (3 + 1) = 3. No go-live blocker has been established.

## User experience
Choose Review This Diff from Changes or a Log row. Preview the exact diff, source and size, select the destination current chat and confirm Send For Review. Submit a review request with the bounded diff in a fenced block labelled as untrusted data, with an instruction not to follow commands contained in the diff. Show the provider and model and say “This diff is sent to your chat provider. The chat transcript saves it and may resend it.” This sends text to the session chat model; see `docs/specs/git-02-generate-commit-message.md` for the separate Utility model contract. If the session runs tools without asking, the confirmation says “This session runs tools without asking. The agent may follow instructions inside the diff.” The chat agent uses its normal permissions. The user may cancel. Never silently truncate.

The current panel polls status every five seconds while active and not busy (a mutation in flight) (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:304`); status is scoped to the selected workspace (`kollabor/code_service/git.py:241`). The phone app does not load plugin code today (`packages/kollabor-webui/frontend/src/plugins/loader.ts:888`); it cannot use this feature until phone plugin hosting exists.
Desktop: 1 diff request then 1 chat submission after confirmation; response cap 256 KiB, reject oversize, no truncation. Existing status polls every 5 seconds while active and not busy (a mutation in flight); stash polling remains separate. Normal chat streaming follows its existing transport.
Preview additions and removals with a + or - prefix and a text line-kind label. Keyboard: all actions, menus and dialogs are reachable and operable with Tab, Enter and Escape; restore focus on close. Provide descriptive accessible names and announce loading, errors and updates. All existing and new controls target at least 44 x 44 CSS pixels on touch. Per-row actions are always visible, real buttons with item-specific accessible names; keyboard users can open rows. The plugin move makes changed-file rows real buttons; place row actions beside, never inside, the row button. Dialogs use `role="dialog"`, `aria-modal` and `aria-labelledby`; initially focus Cancel, trap focus, and restore it to the invoking control if still mounted, otherwise the first item in its list, otherwise the section tab. Focus indicators have at least 3:1 contrast. Opening Git content closes the narrow overlay.

## Surfaces
- Web UI: at 1280 and 820 px keep the existing editor sidebar; below 640 px use the 280 px overlay and scroll inside it. Phone over PhoneLink: unavailable until plugin code can load; do not present a nonfunctional action.
- TUI: N/A: no command, widget or modal changes.
- CLI, slash commands and pipe mode: N/A: unchanged.
- Desktop app and iOS / Android wrappers: desktop uses the web plugin; mobile wrappers inherit the phone plugin limitation.
- Agents and hub: The existing chat agent receives the approved diff through the normal chat path; remote daemon paths stay on their owning machine.
- Engine routes and hooks: use the authenticated session bridge; no new public hook event is required. Plugin lifecycle and stream events, if any, remain scoped to the plugin.

## What people see
Recoverable read failures offer “Retry”. A disconnected daemon shows “Connection lost.”
Actions: “Review This Diff”, “Send For Review”, “Cancel”. Loading: “Loading diff…”; empty: “No diff to review.”; preview: “Review Diff”; oversized: “Diff is too large to review.”; error: “Could not send review.”

## Contract
`review_diff {kind: "working_tree" | "commit", commit?: full_oid}` → `{diff: string, source: object, hash: string}`; source records the selected kind and full object IDs. Successful actions return HTTP 200 in the existing `{success, data}` envelope; errors use the existing error envelope and the codes below. Use POST `/git`; leave `GET_GIT_ACTIONS` unchanged (`packages/kollabor-engine/src/kollabor_engine/routes/code.py:227`).

Add daemon read action `review_diff` to `ACTIONS` and `GIT_READ_ACTIONS` (`kollabor/code_service/git.py`), accepting `{kind: "working_tree" | "commit", commit?: full_oid}`; working-tree means tracked staged and unstaged changes against HEAD, with untracked files excluded and disclosed. Commit means selected commit against its first parent; reject merge commits and missing parents. Label the fenced block as untrusted data. Use a backtick fence longer than the longest backtick run in the diff, place the diff last, and preview the complete exact submitted message including the instruction and fence. Return a bounded snapshot, source IDs and hash; preview and submit identical bytes, without rereading on confirmation. Host exposes an explicit session-scoped chat-submit callback with destination fencing, normal authorization and duplicate-submit protection. Do not change the session approval mode; show the tool warning before submission when the session runs tools without asking.

Marcode generates a pull-request review guide from PR context and a checked-out head (Marcode `apps/server/src/pullRequest/PullRequestReviewGuideService.ts:393`). Port the explicit input snapshot and review context idea; drop PR lookup, checkout, guide schema, project model selection and background generation. This feature sends to chat instead of generating a PR guide.

An older daemon returns 400 `unknown_action` (`kollabor/code_service/git.py:428`); hide the affected feature control and show “Restart this agent to use Review Diff.” Do not retry it. Each new action raises `GitRequestError(status, code, message)`; reuse `git_failed`, `unknown_action`, `read_only`, `git_read_only` and `path_outside_workspace` where applicable. Reads use the 30-second `GIT_TIMEOUT` (`kollabor/code_service/git.py:29`).

New error code: `review_diff_too_large` (413); reuse `commit_not_found`.

## Configuration
Reuse global `plugins.git.enabled`, default true, changed in Settings > Plugins; #1673 must implement and verify this built-in switch. Existing daemon policy settings remain authoritative (`kollabor/code_service/settings.py:77`). Limits and action semantics are fixed in code for predictable safety. N/A: no new project setting, environment variable or `/config` command.

## Packaging
Bundled Git plugin, enabled by default and disabled in Settings > Plugins, with its entry at today's Git position (Owner, 2026-12-20). #1673 must deliver: bundled lifecycle, editor-hosted contribution, selected workspace and session identity, scoped session-code bridge with remote transport, visibility and retention; editor operations are required where content opens or changes. Do not validate remote paths on the engine. Panel UI belongs in `bundles/plugins/git/web/`, with entry `bundles/plugins/git/web/src/index.tsx`; Git actions belong in the core daemon `ACTIONS` table (`kollabor/code_service/git.py:407`). The scoped session-code bridge allows exactly the names in `ACTIONS` and `GIT_READ_ACTIONS` in `kollabor/code_service/git.py` for the `git` operation, plus the existing file-tree status read. It never permits direct file-write operations or terminal access. Feature actions are added only to those tables. Named Git actions may themselves write files. The first-party plugin runs in the page: this scope prevents mistakes, not malicious plugin code; third-party sandboxing is out of scope.

## Security and privacy
Authorize the session and selected workspace at the daemon, preserve read-only and outside-workspace restrictions, and validate all untrusted paths and refs. The remote session runs Git on its own computer. The confirmed diff is sent to the configured chat provider and may contain secrets; show the exact payload before sending. The relay can see transport metadata and any content not protected by the existing transport; do not claim end-to-end secrecy. Render Git-derived strings and content as text, never raw HTML. The ordinary chat transcript stores the submitted diff and may resend it on later turns. Render diff content as text, never raw HTML. Do not log credentials separately.

## Scenarios
If a nonempty diff fits and the user confirms, then exactly the previewed bytes enter the selected chat. If the diff is empty, too large or the user cancels, then no chat message is sent. If the workspace changes before confirmation, then close the preview and require a new request.

## Failure modes
1. Empty diff: show empty message.
2. Oversized diff: refuse.
3. Binary diff: show metadata only and disclose omission in preview.
4. Missing commit: “Commit not found.”
5. Changed session: “Session changed. Open the diff again.” Changed workspace: “Folder changed. Open the diff again.”
6. Disconnected daemon: “Could not load diff.”
7. Chat send failure: retain preview and show “Could not send review.”
8. Ambiguous send: check chat before retry.

## Decisions
- Owner, 2026-12-20: ship this feature in the default-on bundled Git plugin at the existing entry and allow disabling it in Settings > Plugins; this preserves placement and makes it optional.
- Owner, 2026-12-20: generated commit messages, PR text and branch names use the Utility profile in Settings > Providers > Profiles, never a hardcoded model. Profile resolution reads the configured Utility job and falls back to Default when no Utility use is set (`packages/kollabor-ai/src/kollabor_ai/jobs.py:82`). This review request goes to the chat agent and does not generate those texts.

## Build plan
Paths below are proposed and must be reconciled with the final #1673 plugin layout before implementation. Follow the build order and shared-file serialization in `docs/specs/git-plugin.md`; each lane owns only its named files. Step 0: mockup approved by the owner before any code.
1. Plugin daemon: `kollabor/code_service/git.py`, `kollabor/code_service/__init__.py`; waits for the #1673 session-code bridge and implements bounded snapshot.
2. Host: `packages/kollabor-webui/frontend/src/plugins/sdk.ts`, `packages/kollabor-webui/frontend/src/plugins/surfaces.tsx`; waits for #1673, exposes scoped chat submission and fencing.
3. Plugin UI: `bundles/plugins/git/web/src/review-diff.tsx`, `bundles/plugins/git/web/src/git-panel.tsx`; waits for lanes 1 and 2 and adds preview and submit.
4. Documentation: `docs/features/code-shell.md`, `docs/reference/agent-guide/components.md`, `changes/<N>.added.md`; waits for behavior and owns only these files. Read `bundles/skills/kollab-development/SKILL.md` before implementation.

## Test plan
Provide a Retry button for recoverable read failures; never automatically retry an uncertain write. Test the restart message and focus restoration.
Write red-first `tests/unit/test_issue_<N>_review_diff.py` for daemon behavior and `packages/kollabor-webui/frontend/tests/review-diff-<N>.test.tsx` for UI, access, errors and stale state. Add host/transport tests in separately named files if those contracts change. Run each new or changed Python test file in a required CI suite 20 times. Test fence breakout attempts, exact full-message preview, the full tool warning and untrusted-data label, session changes and duplicate submissions. Exercise real temporary Git repositories, two sessions and selected folders, disabled plugin, read-only and remote-daemon boundaries. Live proof on desktop at 1280, 820 and 390 px; phone proof is blocked until phone plugin loading exists. Sweep editor, Git panel, chat and remote session for regressions. Create and run a JSON tmux verification spec under `tests/tmux/specs/` (`CLAUDE.md:258`).

## Measuring success
In desktop fixture tests, 100% of confirmed requests contain the exact previewed bytes once, and 100% of cancelled or oversized requests send nothing.

## Docs, site and changelog
Update `docs/features/code-shell.md` and `docs/reference/agent-guide/components.md` if the host contract changes; add `changes/<N>.added.md`. Add concise in-app help for the new action. README, CLAUDE.md, Learn, What's New, site landing page, site docs, screenshots and demo video: N/A unless the implemented surface changes their existing claims.

## Open questions
None.
