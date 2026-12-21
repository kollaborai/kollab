# feat(webui): create pull requests and show their checks

Issue: parent #3068 (own issue filed after review)  
Status: Draft  
Owner: Web UI  
Priority score: 3.43 | Blocks go-live: no

## Problem
The existing panel uses the selected editor workspace and session (`packages/kollabor-webui/frontend/src/components/code/CodeEditorView.tsx:292`), with requests forwarded to the session daemon (`packages/kollabor-webui/frontend/src/lib/code-fetch.ts:44`, `packages/kollabor-engine/src/kollabor_engine/routes/code.py:124`). These are code observations, not usage measurements. Assumption: people working in Git repositories need this often; frequency has not been measured.
The current daemon action table exposes Git operations but no PR creation or checks (`kollabor/code_service/git.py:407`, `kollabor/code_service/git.py:758`).

## Goal and non-goals
Create a PR from a pushed branch and show its state and check summary in a row below the branch chip. Do not merge, approve, change repository settings, or silently push.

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
Open the Create PR dialog, initially focus Remote, and select the configured remote, base and pushed head, enter title and body, review, and submit. Show the PR link and a separate state and checks row below the branch chip; truncate the branch name first. Opening an existing PR uses a validated host URL. If no PR exists, offer creation; if multiple matches exist, ask the person to select one. Show stale data distinctly when refresh fails.

Desktop web request budget and target response size, not measured: After panel status, one PR-status request before chip details appear; requests sequential: two total. Target status response 64 KiB. Form metadata: one additional request; submit: one request followed by at most one status refresh. Poll PR status at most every 60 seconds while visible, stop hidden; status uses the visible-panel long-poll in spec 19. No polling on the unsupported phone app. Phone app does not load plugin code today; phone request budget is zero until support exists. Controls are keyboard operable with named screen reader labels and at least 44 x 44 CSS pixel touch targets at phone width. As a parity fix, file rows are keyboard operable and row action buttons are always rendered, reachable by Tab and labelled with the file name; status colors also have text (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:55`). Progress and results use a polite status region; errors use role="alert". Use the branch selector’s Radix AlertDialog pattern: focus Cancel initially, close on Escape and return focus to the trigger. Keep busy controls focusable with aria-disabled and move focus to the status or result when done. Action errors persist until dismissed with Dismiss or a new action starts, not until the next status refresh. Initial load errors offer Retry. On folder change, clear the commit draft, staged list, branch name and generated text; disable Commit, Push and Stage All until new status loads.

## Surfaces
- Web UI: at 1280 and 820 px retain the editor sidebar; at 390 px use its narrow layout without horizontal clipping. Phone over PhoneLink: unavailable until plugin loading is implemented; then use the same accessible narrow layout.
- TUI: N/A: no terminal surface changes.
- CLI flags, slash commands and pipe mode: N/A: no changes.
- Desktop app and iOS / Android wrappers: desktop web surface follows the same plugin behavior; phone wrappers remain blocked on plugin loading.
- Agents and hub: no new tool, prompt, skill or hub operation; a remote session runs on its selected daemon.
- Engine routes and hook events: use the authenticated session bridge; no new hook event is specified. Existing plugin event streams must not be confused with Git hooks.

## What people see
Place Create PR in the branch header and the PR state and checks in a separate row below it. Action: “Create PR”; form: “Remote”, “Base Branch”, “Head Branch”, “PR Title”, “PR Body”, “Create PR”, “Cancel”. Chip: “PR Open”, “PR Merged”, “PR Closed”, “Checks Pending”, “Checks Passed”, “Checks Failed”, “Checks Unknown”. Empty: “No PR for this branch.” Loading: “Loading PR status…”. Error: “Could not load PR status.” Submit error: “Could not create PR. Check for an existing PR before retrying.” Stale: “PR status is out of date.” Rate limit: “Rate limited. Try again after {time}.” Show the local time and a Refresh button. Unsupported host: “This remote is not supported.” Missing head: “Push this branch first.” Multiple matches: “Choose a pull request.” Invalid URL: “Could not open this pull request.” Permission denied: “Permission denied. Check GitHub access.” Provide Select, Push or Refresh controls where applicable.

## Contract
The bundled first-party web plugin calls only the session-code `git` operation (`/api/git`) with exactly the names in `ACTIONS` and `GIT_READ_ACTIONS` in `kollabor/code_service/git.py`, plus the existing file-tree status read. It cannot use this bridge for file writes or terminal calls. This scope prevents mistakes by first-party code, not malicious plugin code; third-party sandboxing is out of scope. Git runs on the selected daemon, never in an engine-local process (`kollabor/code_service/__init__.py:119`, `packages/kollabor-engine/src/kollabor_engine/routes/code.py:227`).

Add daemon `ACTIONS` entries `pr_status` and `create_pr` and a GitHub CLI adapter at `kollabor/code_service/github.py`, owned by the backend lane. `pr_status` is a read: add it to `GET_GIT_ACTIONS` and `GIT_READ_ACTIONS`; `create_pr` is a POST write. `pr_status` returns `{prs: [{number, url, state, checks, headOid, updatedAt}], stale}`. `create_pr` takes validated remote, base, head, title, body, `baseOid` and `headOid`; refuse if either remote ref moved. Return the PR identity and `status: created | opened_existing`. Resolve configured repository and branch explicitly, distinguish unknown from passing checks, accept only bounded HTTPS URLs on github.com without userinfo and open with `noopener noreferrer`, and reconcile ambiguous creates before retry. Refuse unsupported hosts, a missing pushed head, local commits ahead of upstream, or a head equal to base. Query the configured host with `git ls-remote` under the repository lock and compare its live base and head OIDs to the request; local tracking refs do not prove the host refs are unchanged. Enforce session authorization and Git write policy. PR calls time out after 60 seconds; reads otherwise use 30 seconds. On timeout reconcile against the host before retrying a create. New error codes: `pr_ref_changed` (409), `pr_host_unsupported` (400), `pr_auth_required` (401), `pr_head_missing` (409), `pr_rate_limited` (429), `pr_outcome_unknown` (502). The initial form creates non-draft PRs; draft selection is not ported.

All new actions raise `GitRequestError(status, code, message)`; reuse `git_failed`, `git_timeout`, `unknown_action` and existing policy refusals. A `400 unknown_action` hides that feature control and shows “Restart this agent to use Create PR.” No capability handshake. Git and hook output can contain secrets: show it only in this session’s panel and never log it. Send it to a model only for generation described in specs 02 and 04, or the confirmed review in spec 20. No redaction is promised. On timeout stop the process group with SIGTERM, then SIGKILL after 2 seconds; never delete `.git/index.lock`. If a later write fails on the lock, show “Git left a lock file. Remove .git/index.lock if no other Git command is running.”

Reference implementation: Marcode maps PRs to branch identity in `apps/server/src/git/GitManager.ts:2470`, and renders Git actions in `apps/web/src/components/GitActionsControl.tsx:1109`. Match on head repository identity and head owner as well as branch, including cross-repository heads. Unlike the reference, ask the user to choose when multiple matches exist. Port head-aware matching and status presentation; drop thread linkage and unsupported host abstractions until implemented.

## Configuration
No new feature setting. The global App Settings > Plugins switch controls availability; the owner requires its default to be on. Read-only and outside-workspace policy remain existing agent settings (`kollabor/code_service/settings.py:20`, `kollabor/code_service/settings.py:77`). Timeouts, output caps and safe Git flags are fixed code limits to keep behavior predictable. App Settings > Plugins controls the plugin.

## Packaging
Bundled Git plugin, on by default, with its entry in the current Git location and a switch in App Settings > Plugins (Owner, 2026-12-20; #1673). #1673 must deliver: bundled web package lifecycle, editor-hosted contribution, selected workspace, session and visibility, session-daemon transport, visibility-aware refresh and retained lifecycle. Preserve editor callbacks for panel parity and validate folders at the daemon boundary. The phone app does not load plugin code today (`packages/kollabor-webui/frontend/src/plugins/loader.ts:888`); phone access is blocked until that separate capability exists.

## Security and privacy
Git fetch, pull and push use the daemon user’s Git credential helper or SSH agent. Kollab does not store, read or send Git credentials. GitHub PR reads and creates use the daemon user’s GitHub CLI login on the daemon; its token never reaches the engine or browser. Only github.com remotes covered by that login are supported. Without `gh` or a login, show “Sign in with the GitHub CLI on this computer”.

Use the selected session's daemon and existing workspace validation, read-only and outside-workspace gates (`kollabor/code_service/git.py:571`, `kollabor/code_service/settings.py:77`). Authenticate every request; never accept a shell command or arbitrary remote URL from the browser. Do not log credentials, diffs, generated text, hook output, or provider tokens. Transport only the necessary data; the relay can observe routing and encrypted traffic metadata, and plaintext only if its actual transport terminates encryption; verify the deployed transport before claiming stronger privacy.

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
- Owner, 2026-12-20: ship in the bundled Git plugin, enabled by default and removable through App Settings > Plugins, at the existing entry; this preserves the current location and makes the panel optional.
- Owner, 2026-12-20: all generated text uses the Utility profile in Settings > Providers > Profiles; do not hardcode a model.
- Spec author: prefer bounded requests, explicit review and stop-on-error to protect the user's work.
- Existing issues #3065, #3076, #3077 and #3078 cover stash defects; #3066, #3067 and #3079 cover commit-view and tab defects. They are outside this feature and are not re-specified.

## Build plan
Step 0: mockup approved by the owner before any code.

- Prerequisite #1673 owns its plugin-host changes and migration. These lanes begin after #1673 is merged and its actual plugin paths are established; paths below are proposed, plugin-owned files, not claims that they exist.
- Backend lane owns `kollabor/code_service/git.py` (new `ACTIONS` entries); implements the daemon actions behind the existing read-only and outside-workspace gates; follow the cross-spec build order in `docs/specs/git-plugin.md`; use the OS file lock on `<git-common-dir>/kollab-write.lock` through `kollabor_config.file_lock.locked_file`, built once by the #1673 daemon lane, for every Git write and every editor save in the repository across sessions and daemons; own the needed GET allowlist changes in `packages/kollabor-engine/src/kollabor_engine/routes/code.py` and read policy changes in `kollabor/code_service/__init__.py`. Waits for #1673 and any named feature prerequisites.
- Web lane owns the feature-specific file named below and exports its component for the plugin lane 3 owner to mount in `bundles/plugins/git/web/src/git-panel.tsx` and `git-types.ts`; implements presentation and request fencing. Waits for backend contract; can start against a fixture.
- Tests lane owns only the test files below; docs lane owns `docs/features/code-shell.md` and `changes/<N>.added.md`. Coordinate shared plugin files with the other feature lanes; never run concurrent writers on the same file.
- Feature web file: `bundles/plugins/git/web/src/pull-request.tsx`. Generation and PR features share contracts; spec 03 waits for specs 02, 04 and 05, and spec 04 integrates with the form in 05. Implement the host bridge on the selected daemon; no engine-local Git shortcut.

## Test plan
Test folder changes clear drafts and disable actions until the new status loads. Test Dismiss and Retry, and linked-worktree writes under the common-directory lock.

Verify the bridge rejects file writes and terminal calls; test keyboard row actions, visible labels, error persistence and the 390 px touch targets.

Red-first: `tests/unit/test_issue_<N>_pull_request.py` and `packages/kollabor-webui/frontend/tests/pull-request-<N>.test.tsx`. Cover each scenario and failure above with deterministic fixtures.

Start with failing tests; use fake providers, local Git repositories and fake host responses, never the internet. Run every new or changed Python file in a required CI suite 20 times; any non-quarantined failure blocks the PR. Verify read-only and outside-workspace rules, selected remote session, hidden/disabled state, stale responses, keyboard and screen reader labels. Live proof: desktop web at 1280, 820 and 390 px; after phone plugin loading ships, repeat on a phone over PhoneLink. Sweep existing stage, commit, push, branch, log and stash behavior. Create and run a JSON tmux verification spec as required by `CLAUDE.md:256`; also verify the web UI in a browser. An independent reviewer runs ui-slop-review on screenshots at 1280, 820 and 390 px before merge.

## Measuring success
Kollab has no usage telemetry yet (#421), so success is measured on fixtures, not counted in the field. Against a fake PR host fixture, 20 create attempts and 20 status reads per check state: each create returns exactly one PR (an ambiguous create is reconciled, never duplicated), and the chip shows Passed, Failed, Pending or Unknown matching the fixture. Target 20 of 20. One live run against a real test repository before release.

## Docs, site and changelog
Update `docs/features/code-shell.md` with behavior and limits, and its `docs/reference/agent-guide/components.md` entry if the contract changes. Update in-app Learn/help and What's New if they describe Git. README, CLAUDE.md, landing page, site docs, screenshots and demo video: review for affected claims; update only if affected. Add `changes/<N>.added.md`; do not edit the release changelog.

## Open questions
None.
