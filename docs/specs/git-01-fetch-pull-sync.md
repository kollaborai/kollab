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

Desktop web request budget and target response size, not measured: Initial panel: one status request before counts appear, with no extra count request; target status response at most 256 KiB. Fetch, Pull or Sync: one action request each, followed by at most one status refresh if the action lacks status. Status uses the visible-panel long-poll in spec 19, with one request held at a time; it stops when hidden. No automatic network fetch. Phone app does not load plugin code today; phone request budget is zero until support exists. Controls are keyboard operable with named screen reader labels and at least 44 x 44 CSS pixel touch targets at phone width. As a parity fix, file rows are keyboard operable and row action buttons are always rendered, reachable by Tab and labelled with the file name; status colors also have text (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:55`). Progress and results use a polite status region; errors use role="alert". Use the branch selector’s Radix AlertDialog pattern: focus Cancel initially, close on Escape and return focus to the trigger. Keep busy controls focusable with aria-disabled and move focus to the status or result when done. Action errors persist until dismissed with Dismiss or a new action starts, not until the next status refresh. Initial load errors offer Retry. On folder change, clear the commit draft, staged list, branch name and generated text; disable Commit, Push and Stage All until new status loads.

## Surfaces
- Web UI: at 1280 and 820 px retain the editor sidebar; at 390 px use its narrow layout without horizontal clipping. Phone over PhoneLink: unavailable until plugin loading is implemented; then use the same accessible narrow layout.
- TUI: N/A: no terminal surface changes.
- CLI flags, slash commands and pipe mode: N/A: no changes.
- Desktop app and iOS / Android wrappers: desktop web surface follows the same plugin behavior; phone wrappers remain blocked on plugin loading.
- Agents and hub: no new tool, prompt, skill or hub operation; a remote session runs on its selected daemon.
- Engine routes and hook events: use the authenticated session bridge; no new hook event is specified. Existing plugin event streams must not be confused with Git hooks.

## What people see
In Changes, place Fetch and Pull by the branch header; place a new Sync button beside Push in the top branch chip row (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:449`). Buttons: “Fetch”, “Pull”, “Sync”. Chip: “Ahead: {n}”, “Behind: {n}”; no upstream: “No upstream”. Loading: “Fetching…”, “Pulling…”, “Syncing…”. Empty: “No upstream configured”. Errors: “Failed to fetch. Check remote authentication.”, “Failed to pull. Commit or stash local changes first.”, “Failed to pull. Resolve the divergent branch outside Kollab.”, “Failed to pull. Configure an upstream branch.”, “Failed to pull. Check remote authentication.”, “Failed to sync. Check the remote before retrying; the push may have completed.”

## Contract
The bundled first-party web plugin calls only the session-code `git` operation (`/api/git`) with exactly the names in `ACTIONS` and `GIT_READ_ACTIONS` in `kollabor/code_service/git.py`, plus the existing file-tree status read. It cannot use this bridge for file writes or terminal calls. This scope prevents mistakes by first-party code, not malicious plugin code; third-party sandboxing is out of scope. Git runs on the selected daemon, never in an engine-local process (`kollabor/code_service/__init__.py:119`, `packages/kollabor-engine/src/kollabor_engine/routes/code.py:227`).

Add `fetch`, `pull`, and `sync` to the daemon `ACTIONS` write table. Their new replies include `{ok, status, completedStep}`; partial failures return `ok: false`, the last completed step and the error inside the success envelope, as stash apply does. Reuse `{branch, upstream, ahead, behind, files}` (`kollabor/code_service/git.py:282`); return `ahead` and `behind` as null when upstream or counts are unavailable and update the panel reader; show “Ahead: unknown” and “Behind: unknown”. Run on the selected daemon, serialize mutations per repository, validate configured upstream and enforce write gates. Hold the repository lock through process exit and policy rechecks, including for linked worktrees. Every Git write in a worktree marked as from a PR runs with `-c core.hooksPath=<empty dir>` until the folder is trusted (#3093). Resolve upstream remote and ref separately, validate both and pass separate argv items. Pull checks `git status --porcelain` under the lock and refuses a dirty tree, then fetches and runs `git merge --ff-only` without autostash or reset. A fast-forward-only pull cannot create merge conflicts; divergence is refused. Sync never pushes after a failed pull. Pin the fetched upstream OID as the merge target and pass the resulting HEAD OID to push; refuse if HEAD moved before push. Reads use 30 seconds; fetch and pull steps use 60 seconds each. Push with pre-push hooks uses 300 seconds. Sync has no total deadline and displays the active step. On a timeout the outcome is unknown: refresh state, name any remaining index lock, and never automatically retry a write. A Sync push timeout also warns the push may have completed.

All new actions raise `GitRequestError(status, code, message)`; reuse `git_failed`, `git_timeout`, `unknown_action` and existing policy refusals. A `400 unknown_action` hides that feature control and shows “Restart this agent to use Fetch, Pull and Sync.” No capability handshake. Git and hook output can contain secrets: show it only in this session’s panel and never log it. Send it to a model only for generation described in specs 02 and 04, or the confirmed review in spec 20. No redaction is promised. On timeout stop the process group with SIGTERM, then SIGKILL after 2 seconds; never delete `.git/index.lock`. If a later write fails on the lock, show “Git left a lock file. Remove .git/index.lock if no other Git command is running.”

Resolve upstream with `git for-each-ref` fields `%(upstream:remotename)` and `%(upstream:remoteref)`; validate each with the existing ref and configured-remote checks (`kollabor/code_service/git.py:603`). The #1673 lock covers every daemon write before checks, in the worker until Git exits. External Git can still race it. Mutations continue to completion or timeout after navigation; show “Still running in the previous folder.” until the daemon reports completion. Push runs the person’s hooks without a separate hook-approval gate, except in untrusted PR worktrees; the confirmation makes this clear. New error codes: `dirty_worktree`, `diverged`, `upstream_missing` (409 each).

Reference implementation: Marcode delegates pull via `apps/server/src/git/GitWorkflowService.ts:469` and declares its RPC in `packages/contracts/src/rpc.ts:2030`. Port explicit pull workflow and result handling; drop its RPC framework and unrelated thread state.

## Configuration
No new feature setting. The global App Settings > Plugins switch controls availability; the owner requires its default to be on. Read-only and outside-workspace policy remain existing agent settings (`kollabor/code_service/settings.py:20`, `kollabor/code_service/settings.py:77`). Timeouts, output caps and safe Git flags are fixed code limits to keep behavior predictable. App Settings > Plugins controls the plugin.

## Packaging
Bundled Git plugin, on by default, with its entry in the current Git location and a switch in App Settings > Plugins (Owner, 2026-12-20; #1673). #1673 must deliver: bundled web package lifecycle, editor-hosted contribution, selected workspace, session and visibility, session-daemon transport, visibility-aware refresh and retained lifecycle. Preserve editor callbacks for panel parity and validate folders at the daemon boundary. The phone app does not load plugin code today (`packages/kollabor-webui/frontend/src/plugins/loader.ts:888`); phone access is blocked until that separate capability exists.

## Security and privacy
Git fetch, pull and push use the daemon user’s Git credential helper or SSH agent. Kollab does not store, read or send Git credentials. GitHub PR reads and creates use the daemon user’s GitHub CLI login on the daemon; its token never reaches the engine or browser. Only github.com remotes covered by that login are supported. Without `gh` or a login, show “Sign in with the GitHub CLI on this computer”.

Use the selected session's daemon and existing workspace validation, read-only and outside-workspace gates (`kollabor/code_service/git.py:571`, `kollabor/code_service/settings.py:77`). Authenticate every request; never accept a shell command or arbitrary remote URL from the browser. Do not log credentials, diffs, generated text, hook output, or provider tokens. Transport only the necessary data; the relay can observe routing and encrypted traffic metadata, and plaintext only if its actual transport terminates encryption; verify the deployed transport before claiming stronger privacy.

Remote Git or PR requests send repository and branch metadata to the configured remote; do not expose credentials to the frontend.

## Scenarios
- If upstream exists and fetch succeeds, then update counts; if it does not, then show No upstream.
- If behind and fast-forward is possible, then Pull updates the branch; if histories diverge, then Pull leaves it unchanged.
- If pull succeeds and push succeeds, then Sync completes; if pull fails, then Sync never pushes.

## Failure modes
1. Missing upstream: explain and disable actions.
2. Authentication failure: report fetch/push failure.
3. Divergence: stop without merging.
4. Dirty working tree blocks pull: retain changes and report.
5. Policy denial: show refusal.
6. Fetch or pull times out after 60 seconds; push with pre-push hooks after 300 seconds. A failed post-merge hook or disconnect stops the flow; show the uncertain result and refresh before retry.
7. Session changes: discard stale response.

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
- Feature web file: `bundles/plugins/git/web/src/sync-controls.tsx`. Generation and PR features share contracts; spec 03 waits for specs 02, 04 and 05, and spec 04 integrates with the form in 05. Implement the host bridge on the selected daemon; no engine-local Git shortcut.

## Test plan
Test folder changes clear drafts and disable actions until the new status loads. Test Dismiss and Retry, and linked-worktree writes under the common-directory lock.

Verify the bridge rejects file writes and terminal calls; test keyboard row actions, visible labels, error persistence and the 390 px touch targets.

Red-first: `tests/unit/test_issue_<N>_git_sync.py` and `packages/kollabor-webui/frontend/tests/git-sync-<N>.test.tsx`. Cover each scenario and failure above with deterministic fixtures.

Start with failing tests; use fake providers, local Git repositories and fake host responses, never the internet. Run every new or changed Python file in a required CI suite 20 times; any non-quarantined failure blocks the PR. Verify read-only and outside-workspace rules, selected remote session, hidden/disabled state, stale responses, keyboard and screen reader labels. Live proof: desktop web at 1280, 820 and 390 px; after phone plugin loading ships, repeat on a phone over PhoneLink. Sweep existing stage, commit, push, branch, log and stash behavior. Create and run a JSON tmux verification spec as required by `CLAUDE.md:256`; also verify the web UI in a browser. An independent reviewer runs ui-slop-review on screenshots at 1280, 820 and 390 px before merge.

## Measuring success
Kollab has no usage telemetry yet (#421), so success is measured on fixtures, not counted in the field. A desktop browser run against a fixture repository with a local bare remote, repeated 20 times: Fetch updates Ahead and Behind to match `git rev-list --left-right --count` every time; Pull fast-forwards when behind and leaves HEAD unchanged when diverged; Sync never pushes after a failed pull. Pin the fetched upstream OID as the merge target and pass the resulting HEAD OID to push; refuse if HEAD moved before push. Target 20 of 20 for each.

## Docs, site and changelog
Update `docs/features/code-shell.md` with behavior and limits, and its `docs/reference/agent-guide/components.md` entry if the contract changes. Update in-app Learn/help and What's New if they describe Git. README, CLAUDE.md, landing page, site docs, screenshots and demo video: review for affected claims; update only if affected. Add `changes/<N>.added.md`; do not edit the release changelog.

## Open questions
None.
