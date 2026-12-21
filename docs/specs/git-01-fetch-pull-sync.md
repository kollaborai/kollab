# feat(webui): fetch, pull and sync from the Git panel

Issue: parent #3068 (own issue filed after review)  
Status: Draft  
Owner: Web UI  
Priority score: 6.75 | Blocks go-live: no

## Problem
The existing panel uses the selected editor workspace and session (`packages/kollabor-webui/frontend/src/components/code/CodeEditorView.tsx:292`), with requests forwarded to the session daemon (`packages/kollabor-webui/frontend/src/lib/code-fetch.ts:44`, `packages/kollabor-engine/src/kollabor_engine/routes/code.py:124`). These are code observations, not usage measurements. Assumption: people working in Git repositories need this often; frequency has not been measured.
Status already computes upstream, ahead and behind from local remote-tracking refs (`kollabor/code_service/git.py:241`); the current action table has push but no fetch or pull (`kollabor/code_service/git.py:758`).

## Goal and non-goals
Provide Fetch, fast-forward Pull and Sync with visible counts. Do not rebase, merge divergent histories, force push, or change remotes.

## Value and priority
| Factor | Scale | Score | Why |
|---|---|---|---|
| Value | 1–5 | 3 | Removes separate terminal steps. |
| Reach | 1–5 | 3 | Assumed weekly use. |
| Confidence | 1–3 | 3 | The owner asked for this directly on 2026-12-20 after using the panel. |
| Effort | 1, 2, 3, 5, 8 | 3 | Three actions and edge cases need integration. |
| Upkeep | 0–2 | 1 | Remote behavior needs maintenance. |

Priority score = 3 x 3 x 3 / (3 + 1) = 6.75. Estimates are assumptions.

## User experience
The person sees counts, chooses Fetch, Pull or Sync, and sees the updated status. Fetch contacts the configured upstream remote; Pull fetches then fast-forwards only; Sync fetches, fast-forwards, then pushes only after pull succeeds. Refuse divergence or missing upstream. Never silently stash or discard changes.

Desktop web request budget and target response size, not measured: Initial panel: one status request before counts appear, with no extra count request; target status response at most 256 KiB. Fetch, Pull or Sync: one action request each, followed by at most one status refresh if the action lacks status. Status polls every 5 seconds while visible and idle, stops hidden (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:304`). No automatic network fetch. Phone app does not load plugin code today; phone request budget is zero until support exists. All controls are keyboard operable, have matching screen reader names, announce progress/errors without stealing focus, and use at least 44 x 44 CSS pixel touch targets at phone width.

## Surfaces
- Web UI: at 1280 and 820 px retain the editor sidebar; at 390 px use its narrow layout without horizontal clipping. Phone over PhoneLink: unavailable until plugin loading is implemented; then use the same accessible narrow layout.
- TUI: N/A: no terminal surface changes.
- CLI flags, slash commands and pipe mode: N/A: no changes.
- Desktop app and iOS / Android wrappers: desktop web surface follows the same plugin behavior; phone wrappers remain blocked on plugin loading.
- Agents and hub: no new tool, prompt, skill or hub operation; a remote session runs on its selected daemon.
- Engine routes and hook events: use the authenticated session bridge; no new hook event is specified. Existing plugin event streams must not be confused with Git hooks.

## What people see
Buttons: “Fetch”, “Pull”, “Sync”. Chip: “Ahead: {n}”, “Behind: {n}”; no upstream: “No Upstream”. Loading: “Fetching…”, “Pulling…”, “Syncing…”. Empty: “No Upstream Configured”. Errors: “Could not fetch.”, “Could not pull. Resolve the branch state and retry.”, “Could not sync. Check the remote before retrying.”

## Contract
Extend the #1673 session-code capability with `fetch`, `pull`, `sync` actions and typed `{ok, status, completedStep}` replies. Reuse `{branch, upstream, ahead, behind, files}` (`kollabor/code_service/git.py:282`); represent unavailable counts as unknown, not zero. Run on the selected daemon, serialize mutations per repository, validate configured upstream and enforce write gates. Pull uses fast-forward-only; Sync never pushes after a failed pull.

Reference implementation: Marcode delegates pull via `apps/server/src/git/GitWorkflowService.ts:469` and declares its RPC in `packages/contracts/src/rpc.ts:2030`. Port explicit pull workflow and result handling; drop its RPC framework and unrelated thread state.

## Configuration
No new feature setting. The existing global plugin enabled switch controls availability; the owner requires its default to be on. Read-only and outside-workspace policy remain existing agent settings (`kollabor/code_service/settings.py:20`, `kollabor/code_service/settings.py:77`). Timeouts, output caps and safe Git flags are fixed code limits to keep behavior predictable. Settings > Plugins controls the plugin.

## Packaging
Bundled Git plugin, on by default, with its entry in the current Git location and a switch in Settings > Plugins (Owner, 2026-12-20; #1673). Prerequisites from the Git plugin spec (`docs/specs/git-plugin.md`): bundled web package lifecycle (gap 1), editor-hosted contribution (2), selected workspace/session/visibility (3), session-daemon transport (5), visibility-aware refresh (7), and retained lifecycle (8). Preserve editor callbacks (4) for existing panel parity; validate folders at their owning daemon boundary (6). The phone app does not load plugin code today (`packages/kollabor-webui/frontend/src/plugins/loader.ts:888`); phone access is blocked until that separate capability exists.

## Security and privacy
Use the selected session's daemon and existing workspace validation, read-only and outside-workspace gates (`kollabor/code_service/__init__.py:51`, `kollabor/code_service/settings.py:77`). Authenticate every request; never accept a shell command or arbitrary remote URL from the browser. Do not log credentials, diffs, generated text, hook output, or provider tokens. Transport only the necessary data; the relay can observe routing and encrypted traffic metadata, and plaintext only if its actual transport terminates encryption; verify the deployed transport before claiming stronger privacy.

Remote Git or PR requests send repository and branch metadata to the configured remote; do not expose credentials to the frontend.

## Scenarios
- If upstream exists and fetch succeeds, then update counts; if it does not, then show No Upstream.
- If behind and fast-forward is possible, then Pull updates the branch; if histories diverge, then Pull leaves it unchanged.
- If pull succeeds and push succeeds, then Sync completes; if pull fails, then Sync never pushes.

## Failure modes
1. Missing upstream: explain and disable actions.
2. Authentication failure: report fetch/push failure.
3. Divergence: stop without merging.
4. Dirty working tree blocks pull: retain changes and report.
5. Policy denial: show refusal.
6. Timeout or disconnect: show uncertain result and refresh before retry.
7. Session changes: discard stale response.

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
- Feature web file: `bundles/plugins/git/web/src/sync-controls.tsx`. Generation and PR features share contracts; spec 03 waits for specs 02, 04 and 05, and spec 04 integrates with the form in 05. Implement the host bridge on the selected daemon; no engine-local Git shortcut.

## Test plan
Red-first: `tests/unit/test_issue_<N>_git_sync.py` and `packages/kollabor-webui/frontend/tests/git-sync-<N>.test.tsx`. Cover each scenario and failure above with deterministic fixtures.

Start with failing tests; use fake providers, local Git repositories and fake host responses, never the internet. Run every new or changed Python file in a required CI suite 20 times; any non-quarantined failure blocks the PR. Verify read-only and outside-workspace rules, selected remote session, hidden/disabled state, stale responses, keyboard and screen reader labels. Live proof: desktop web at 1280, 820 and 390 px; after phone plugin loading ships, repeat on a phone over PhoneLink. Sweep existing stage, commit, push, branch, log and stash behavior. Tmux spec: N/A: TUI is not touched.

## Measuring success
Kollab has no usage telemetry yet (#421), so success is measured on fixtures, not counted in the field. A desktop browser run against a fixture repository with a local bare remote, repeated 20 times: Fetch updates Ahead and Behind to match `git rev-list --left-right --count` every time; Pull fast-forwards when behind and leaves HEAD unchanged when diverged; Sync never pushes after a failed pull. Target 20 of 20 for each.

## Docs, site and changelog
Update `docs/features/code-shell.md` with behavior and limits, and its `docs/reference/agent-guide/components.md` entry if the contract changes. Update in-app Learn/help and What's New if they describe Git. README, CLAUDE.md, landing page, site docs, screenshots and demo video: review for affected claims; update only if affected. Add `changes/<N>.added.md`; do not edit the release changelog.

## Open questions
None.
