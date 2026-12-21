# feat(webui): commit, push and open a PR in one action

Issue: parent #3068 (own issue filed after review)  
Status: Draft  
Owner: Web UI  
Priority score: 2.4 | Blocks go-live: no

## Problem
The existing panel uses the selected editor workspace and session (`packages/kollabor-webui/frontend/src/components/code/CodeEditorView.tsx:292`), with requests forwarded to the session daemon (`packages/kollabor-webui/frontend/src/lib/code-fetch.ts:44`, `packages/kollabor-engine/src/kollabor_engine/routes/code.py:124`). These are code observations, not usage measurements. Assumption: people working in Git repositories need this often; frequency has not been measured.
Commit and push are separate daemon actions (`kollabor/code_service/git.py:564`, `kollabor/code_service/git.py:603`); the current panel serializes mutations (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:307`).

## Goal and non-goals
Run one explicit Commit, Push And Open PR action with progress and live Git hook output. Keep completed steps when a later step fails. Do not force push, stage extra files, or merge a PR.

## Value and priority
| Factor | Scale | Score | Why |
|---|---|---|---|
| Value | 1–5 | 4 | Combines several distinct actions. |
| Reach | 1–5 | 3 | Assumed weekly use. |
| Confidence | 1–3 | 2 | Existing operations establish the sequence; usage is unmeasured. |
| Effort | 1, 2, 3, 5, 8 | 8 | Streaming and recovery need substantial work. |
| Upkeep | 0–2 | 2 | Remote hosts and hooks need upkeep. |

Priority score = 4 x 3 x 2 / (8 + 2) = 2.4. Estimates are assumptions.

## User experience
The person stages files, enters a message, and chooses Commit, Push And Open PR. Show a review confirmation with branch, target, staged scope and any external data sent. On the default branch, generate and validate a feature branch name with Utility, create and switch to it, then commit. Otherwise use the current branch. Push, create the PR using the reviewed editable title and body, then open its safe URL. Show each stage and live hook output. A run stops at the first failure; offer only a state-aware resume after reconciliation.

Desktop web request budget and target response size, not measured: Panel initially needs one status request; target 256 KiB. A run needs one start request then one progress stream, plus at most one reconciliation request after disconnect; target event 8 KiB, retained output 256 KiB. No additional polling while the stream is connected. Existing status polling every 5 seconds pauses while busy or hidden (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:304`). Phone app does not load plugin code today; phone request budget is zero until support exists. All controls are keyboard operable, have matching screen reader names, announce progress/errors without stealing focus, and use at least 44 x 44 CSS pixel touch targets at phone width.

## Surfaces
- Web UI: at 1280 and 820 px retain the editor sidebar; at 390 px use its narrow layout without horizontal clipping. Phone over PhoneLink: unavailable until plugin loading is implemented; then use the same accessible narrow layout.
- TUI: N/A: no terminal surface changes.
- CLI flags, slash commands and pipe mode: N/A: no changes.
- Desktop app and iOS / Android wrappers: desktop web surface follows the same plugin behavior; phone wrappers remain blocked on plugin loading.
- Agents and hub: no new tool, prompt, skill or hub operation; a remote session runs on its selected daemon.
- Engine routes and hook events: use the authenticated session bridge; no new hook event is specified. Existing plugin event streams must not be confused with Git hooks.

## What people see
Action: “Commit, push and open PR”; confirmation “Review Action”, “Start Action”, “Cancel”. Steps: “Creating Branch”, “Committing”, “Pushing”, “Creating PR”, “Opening PR”. Output: “Git Hook Output”; empty: “No hook output yet.” Error: “Action stopped. Review completed steps before retrying.”

## Contract
After specs 02, 04 and 05, add daemon-bound `start_stacked_action` returning `{runId}` and authenticated run-event stream `{sequence, step, state, output?, result?}`; reconnect with sequence, bounded output and repository/session ownership. Persist run state across brief disconnects; do not retry an uncertain commit, push or PR create without checking actual state. Validate generated names with Git ref validation and collision checks, never interpolate shell. Detect default branch from the selected remote; if unknown, stop. Reuse policy gates for every write. Utility resolution: `packages/kollabor-ai/src/kollabor_ai/jobs.py:82`.

Reference implementation: T3-derived Marcode provides the control (`apps/web/src/components/GitActionsControl.tsx:1109`), stacked workflow (`apps/server/src/git/GitManager.ts:4591`), RPC (`packages/contracts/src/rpc.ts:2058`) and branch generation (`apps/server/src/orchestration-v2/ThreadLaunchService.ts:674`). Port ordered steps and progress; drop thread-specific wiring and provider-specific models.

## Configuration
No new feature setting. The existing global plugin enabled switch controls availability; the owner requires its default to be on. Read-only and outside-workspace policy remain existing agent settings (`kollabor/code_service/settings.py:20`, `kollabor/code_service/settings.py:77`). Timeouts, output caps and safe Git flags are fixed code limits to keep behavior predictable. Settings > Plugins controls the plugin.

## Packaging
Bundled Git plugin, on by default, with its entry in the current Git location and a switch in Settings > Plugins (Owner, 2026-12-20; #1673). Prerequisites from the Git plugin spec (`docs/specs/git-plugin.md`): bundled web package lifecycle (gap 1), editor-hosted contribution (2), selected workspace/session/visibility (3), session-daemon transport (5), visibility-aware refresh (7), and retained lifecycle (8). Preserve editor callbacks (4) for existing panel parity; validate folders at their owning daemon boundary (6). The phone app does not load plugin code today (`packages/kollabor-webui/frontend/src/plugins/loader.ts:888`); phone access is blocked until that separate capability exists.

## Security and privacy
Use the selected session's daemon and existing workspace validation, read-only and outside-workspace gates (`kollabor/code_service/__init__.py:51`, `kollabor/code_service/settings.py:77`). Authenticate every request; never accept a shell command or arbitrary remote URL from the browser. Do not log credentials, diffs, generated text, hook output, or provider tokens. Transport only the necessary data; the relay can observe routing and encrypted traffic metadata, and plaintext only if its actual transport terminates encryption; verify the deployed transport before claiming stronger privacy.

Generation sends bounded repository content to the configured Utility provider only after the person requests it; PR submission sends reviewed text and branch metadata to the selected host. Git hooks may expose local output, so treat it as sensitive and render it as text.

## Scenarios
- If on the default branch and a valid name is available, then create and switch to a feature branch; if default branch is unknown or name invalid, then stop before changes.
- If commit succeeds and push fails, then retain the commit and stop; if push succeeds, then create the PR.
- If the connection drops and the outcome is uncertain, then reconcile before resume; if a PR already exists, then show it rather than create a duplicate.

## Failure modes
1. Missing staged files: stop before writing.
2. Invalid or colliding generated name: request retry without switching.
3. Hook fails: stream output and stop.
4. Push rejected: retain commit and report.
5. PR host rejects: retain branch and push.
6. Lost stream: reconcile before retry.
7. Provider failure: stop without branch creation.
8. Read-only or outside-workspace denial: stop.
9. Unsafe PR URL: do not open.

## Decisions
- Owner, 2026-12-20: ship in the bundled Git plugin, enabled by default and removable through Settings > Plugins, at the existing entry; this preserves the current location and makes the panel optional.
- Owner, 2026-12-20: all generated text uses the Utility profile in Settings > Providers > Profiles; do not hardcode a model.
- Spec author: prefer bounded requests, explicit review and stop-on-error to protect the user's work.
- Existing issues #3065, #3076, #3077 and #3078 cover stash defects; #3066, #3067 and #3079 cover commit-view and tab defects. They are outside this feature and are not re-specified.

## Build plan
- Prerequisite #1673 owns its plugin-host changes and migration. These lanes begin after its actual plugin paths are established; paths below are proposed, plugin-owned files, not claims that they exist.
- Backend lane owns `kollabor/code_service/git.py` (new `ACTIONS` entries); implements the daemon actions behind the existing read-only and outside-workspace gates; one writer at a time on `git.py`. Waits for #1673 and any named feature prerequisites.
- Web lane owns `bundles/plugins/git/web/src/git-panel.tsx`, `bundles/plugins/git/web/src/git-types.ts` and the feature-specific file named below; implements presentation and request fencing. Waits for backend contract; can start against a fixture.
- Tests lane owns only the test files below; docs lane owns `docs/features/code-shell.md` and `changes/<N>.added.md`. Coordinate shared plugin files with the other feature lanes; never run concurrent writers on the same file.
- Feature web file: `bundles/plugins/git/web/src/stacked-action.tsx`. Generation and PR features share contracts; spec 03 waits for specs 02, 04 and 05, and spec 04 integrates with the form in 05. Implement the host bridge on the selected daemon; no engine-local Git shortcut.

## Test plan
Red-first: `tests/unit/test_issue_<N>_git_stacked_action.py` and `packages/kollabor-webui/frontend/tests/git-stacked-action-<N>.test.tsx`. Cover each scenario and failure above with deterministic fixtures.

Start with failing tests; use fake providers, local Git repositories and fake host responses, never the internet. Run every new or changed Python file in a required CI suite 20 times; any non-quarantined failure blocks the PR. Verify read-only and outside-workspace rules, selected remote session, hidden/disabled state, stale responses, keyboard and screen reader labels. Live proof: desktop web at 1280, 820 and 390 px; after phone plugin loading ships, repeat on a phone over PhoneLink. Sweep existing stage, commit, push, branch, log and stash behavior. Tmux spec: N/A: TUI is not touched.

## Measuring success
Kollab has no usage telemetry yet (#421), so success is measured on fixtures, not counted in the field. A desktop run against a fixture repository and a local bare remote with a fake PR host, repeated 20 times per path: the clean path reaches Open PR; a failing pre-commit hook stops at Commit with its output shown; a rejected push stops at Push with the commit kept. Target 20 of 20 per path, and zero force pushes in the remote's reflog.

## Docs, site and changelog
Update `docs/features/code-shell.md` with behavior and limits, and its `docs/reference/agent-guide/components.md` entry if the contract changes. Update in-app Learn/help and What's New if they describe Git. README, CLAUDE.md, landing page, site docs, screenshots and demo video: review for affected claims; update only if affected. Add `changes/<N>.added.md`; do not edit the release changelog.

## Open questions
Where should durable run state live across daemon restart, and how long should completed output be retained?
