# feat(webui): create pull requests and show their checks

Issue: parent #3068 (own issue filed after review)  
Status: Draft  
Owner: Web UI  
Priority score: 3.43 | Blocks go-live: no

## Problem
The existing panel uses the selected editor workspace and session (`packages/kollabor-webui/frontend/src/components/code/CodeEditorView.tsx:292`), with requests forwarded to the session daemon (`packages/kollabor-webui/frontend/src/lib/code-fetch.ts:44`, `packages/kollabor-engine/src/kollabor_engine/routes/code.py:124`). These are code observations, not usage measurements. Assumption: people working in Git repositories need this often; frequency has not been measured.
The current daemon action table exposes Git operations but no PR creation or checks (`kollabor/code_service/git.py:407`, `kollabor/code_service/git.py:758`).

## Goal and non-goals
Create a PR from a pushed branch and show its state and check summary on the branch chip. Do not merge, approve, change repository settings, or silently push.

## Value and priority
| Factor | Scale | Score | Why |
|---|---|---|---|
| Value | 1–5 | 4 | Adds PR creation and visibility inside the panel. |
| Reach | 1–5 | 3 | Assumed weekly use. |
| Confidence | 1–3 | 2 | A common Git workflow is inferred, not measured. |
| Effort | 1, 2, 3, 5, 8 | 5 | Host integration, auth and state need work. |
| Upkeep | 0–2 | 2 | Host APIs and rate limits need upkeep. |

Priority score = 4 x 3 x 2 / (5 + 2) = 3.43. Estimates are assumptions.

## User experience
Choose Create PR, select the configured remote, base and pushed head, enter title and body, review, and submit. Show the PR link and chip state plus checks. Opening an existing PR uses a validated host URL. If no PR exists, offer creation; if multiple matches exist, ask the person to select one. Show stale data distinctly when refresh fails.

Desktop web request budget and target response size, not measured: After panel status, one PR-status request before chip details appear; requests sequential: two total. Target status response 64 KiB. Form metadata: one additional request; submit: one request followed by at most one status refresh. Poll PR status at most every 60 seconds while visible, stop hidden; status remains at 5 seconds visible (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:304`). No polling on the unsupported phone app. Phone app does not load plugin code today; phone request budget is zero until support exists. All controls are keyboard operable, have matching screen reader names, announce progress/errors without stealing focus, and use at least 44 x 44 CSS pixel touch targets at phone width.

## Surfaces
- Web UI: at 1280 and 820 px retain the editor sidebar; at 390 px use its narrow layout without horizontal clipping. Phone over PhoneLink: unavailable until plugin loading is implemented; then use the same accessible narrow layout.
- TUI: N/A: no terminal surface changes.
- CLI flags, slash commands and pipe mode: N/A: no changes.
- Desktop app and iOS / Android wrappers: desktop web surface follows the same plugin behavior; phone wrappers remain blocked on plugin loading.
- Agents and hub: no new tool, prompt, skill or hub operation; a remote session runs on its selected daemon.
- Engine routes and hook events: use the authenticated session bridge; no new hook event is specified. Existing plugin event streams must not be confused with Git hooks.

## What people see
Action: “Create PR”; form: “Remote”, “Base Branch”, “Head Branch”, “PR Title”, “PR Body”, “Create PR”, “Cancel”. Chip: “PR Open”, “PR Merged”, “PR Closed”, “Checks Pending”, “Checks Passed”, “Checks Failed”, “Checks Unknown”. Empty: “No PR for this branch.” Loading: “Loading PR Status…”. Error: “Could not load PR status.” Submit error: “Could not create PR. Check for an existing PR before retrying.”

## Contract
Add plugin host adapter for GitHub PRs using authenticated credentials available on the selected daemon; do not assume credentials on the engine host. `pr_status` returns `{pr: null | {number, url, state, checks, headOid, updatedAt}, stale}`; `create_pr` takes validated remote, base, head, title and body and returns the same identity. Resolve configured repository and branch explicitly, distinguish unknown from passing checks, sanitize URLs, and reconcile ambiguous creates before retry. Refuse unsupported hosts and missing pushed head. Enforce session authorization and Git write policy.

Reference implementation: Marcode maps PRs to branch identity in `apps/server/src/git/GitManager.ts:2470`, and renders Git actions in `apps/web/src/components/GitActionsControl.tsx:1109`. Port head-aware matching and status presentation; drop thread linkage and unsupported host abstractions until implemented.

## Configuration
No new feature setting. The existing global plugin enabled switch controls availability; the owner requires its default to be on. Read-only and outside-workspace policy remain existing agent settings (`kollabor/code_service/settings.py:20`, `kollabor/code_service/settings.py:77`). Timeouts, output caps and safe Git flags are fixed code limits to keep behavior predictable. Settings > Plugins controls the plugin.

## Packaging
Bundled Git plugin, on by default, with its entry in the current Git location and a switch in Settings > Plugins (Owner, 2026-12-20; #1673). Prerequisites from the Git plugin spec (`docs/specs/git-plugin.md`): bundled web package lifecycle (gap 1), editor-hosted contribution (2), selected workspace/session/visibility (3), session-daemon transport (5), visibility-aware refresh (7), and retained lifecycle (8). Preserve editor callbacks (4) for existing panel parity; validate folders at their owning daemon boundary (6). The phone app does not load plugin code today (`packages/kollabor-webui/frontend/src/plugins/loader.ts:888`); phone access is blocked until that separate capability exists.

## Security and privacy
Use the selected session's daemon and existing workspace validation, read-only and outside-workspace gates (`kollabor/code_service/__init__.py:51`, `kollabor/code_service/settings.py:77`). Authenticate every request; never accept a shell command or arbitrary remote URL from the browser. Do not log credentials, diffs, generated text, hook output, or provider tokens. Transport only the necessary data; the relay can observe routing and encrypted traffic metadata, and plaintext only if its actual transport terminates encryption; verify the deployed transport before claiming stronger privacy.

Remote Git or PR requests send repository and branch metadata to the configured remote; do not expose credentials to the frontend.

## Scenarios
- If one matching PR exists and checks pass, then show PR Open and Checks Passed; if checks are unavailable, then show Checks Unknown.
- If no matching PR exists and the branch is pushed, then allow creation; if the branch is not pushed, then ask the person to push first.
- If submission times out and a matching PR exists, then show it; if the outcome is unknown, then require reconciliation before retry.

## Failure modes
1. Unsupported host: explain and disable creation.
2. Missing authentication: request host authentication.
3. No pushed head: refuse creation.
4. Multiple matches: ask for selection.
5. Rate limit: show stale state and retry time.
6. Host timeout: reconcile before retry.
7. Invalid URL: do not open.
8. Permission denied: show error without exposing credentials.
9. Hidden panel: stop polling.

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
- Feature web file: `bundles/plugins/git/web/src/pull-request.tsx`. Generation and PR features share contracts; spec 03 waits for specs 02, 04 and 05, and spec 04 integrates with the form in 05. Implement the host bridge on the selected daemon; no engine-local Git shortcut.

## Test plan
Red-first: `tests/unit/test_issue_<N>_pull_request.py` and `packages/kollabor-webui/frontend/tests/pull-request-<N>.test.tsx`. Cover each scenario and failure above with deterministic fixtures.

Start with failing tests; use fake providers, local Git repositories and fake host responses, never the internet. Run every new or changed Python file in a required CI suite 20 times; any non-quarantined failure blocks the PR. Verify read-only and outside-workspace rules, selected remote session, hidden/disabled state, stale responses, keyboard and screen reader labels. Live proof: desktop web at 1280, 820 and 390 px; after phone plugin loading ships, repeat on a phone over PhoneLink. Sweep existing stage, commit, push, branch, log and stash behavior. Tmux spec: N/A: TUI is not touched.

## Measuring success
Kollab has no usage telemetry yet (#421), so success is measured on fixtures, not counted in the field. Against a fake PR host fixture, 20 create attempts and 20 status reads per check state: each create returns exactly one PR (an ambiguous create is reconciled, never duplicated), and the chip shows Passed, Failed, Pending or Unknown matching the fixture. Target 20 of 20. One live run against a real test repository before release.

## Docs, site and changelog
Update `docs/features/code-shell.md` with behavior and limits, and its `docs/reference/agent-guide/components.md` entry if the contract changes. Update in-app Learn/help and What's New if they describe Git. README, CLAUDE.md, landing page, site docs, screenshots and demo video: review for affected claims; update only if affected. Add `changes/<N>.added.md`; do not edit the release changelog.

## Open questions
Which GitHub authentication mechanism and approved scopes should the selected daemon use?
