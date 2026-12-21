# feat(webui): commit, push and open a PR in one action

Issue: parent #3068 (own issue filed after review)  
Status: Draft  
Owner: Web UI  
Priority score: 2.4 | Blocks go-live: no

## Problem
The existing panel uses the selected editor workspace and session (`packages/kollabor-webui/frontend/src/components/code/CodeEditorView.tsx:292`), with requests forwarded to the session daemon (`packages/kollabor-webui/frontend/src/lib/code-fetch.ts:44`, `packages/kollabor-engine/src/kollabor_engine/routes/code.py:124`). These are code observations, not usage measurements. Assumption: people working in Git repositories need this often; frequency has not been measured.
Commit and push are separate daemon actions (`kollabor/code_service/git.py:564`, `kollabor/code_service/git.py:603`); the current panel serializes mutations (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:307`).

## Goal and non-goals
Run one explicit Commit, Push and Open PR action with progress and Git hook output. Keep completed steps when a later step fails. Do not force push, stage extra files, or merge a PR.

## Value and priority
| Factor | Scale | Score | Why |
|---|---|---|---|
| Value | 1–5 | 4 | Combines several distinct actions. |
| Reach | 1–5 | 3 | Assumed weekly use. |
| Confidence | 1–3 | 2 | Existing operations establish the sequence; usage is unmeasured. |
| Effort | 1, 2, 3, 5, 8 | 8 | Host integration and recovery need substantial work. |
| Upkeep | 0–2 | 2 | Remote hosts and hooks need upkeep. |

Priority score = 4 x 3 x 2 / (8 + 2) = 2.4. Estimates are assumptions.

## User experience
The person stages files, enters a message, and chooses Commit, Push and Open PR. Show a review confirmation with branch, target, staged scope and any external data sent. On the default branch, generate and validate a feature branch name with Utility, create and switch to it, then commit. Otherwise use the current branch. Push, create the PR using the reviewed editable title and body, then open its safe URL. Show each stage and show hook output after the commit response. A run stops at the first failure; offer only a state-aware resume after reconciliation.

Desktop web request budget and target response size, not measured: Panel initially needs one status request; target 256 KiB. A run uses separate ordered branch, commit, push and create requests as needed, then refreshes status; each response is bounded by 512 KiB. After interruption, reconciliation reads Git and PR state before another write. Status uses the visible-panel long-poll in spec 19, with one request held at a time; it stops when hidden. Phone app does not load plugin code today; phone request budget is zero until support exists. Controls are keyboard operable with named screen reader labels and at least 44 x 44 CSS pixel touch targets at phone width. As a parity fix, file rows are keyboard operable and row action buttons are always rendered, reachable by Tab and labelled with the file name; status colors also have text (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:55`). Progress and results use a polite status region; errors use role="alert". Use the branch selector’s Radix AlertDialog pattern: focus Cancel initially, close on Escape and return focus to the trigger. Keep busy controls focusable with aria-disabled and move focus to the status or result when done. Action errors persist until dismissed with Dismiss or a new action starts, not until the next status refresh. Initial load errors offer Retry. On folder change, clear the commit draft, staged list, branch name and generated text; disable Commit, Push and Stage All until new status loads.

## Surfaces
- Web UI: at 1280 and 820 px retain the editor sidebar; at 390 px use its narrow layout without horizontal clipping. Phone over PhoneLink: unavailable until plugin loading is implemented; then use the same accessible narrow layout.
- TUI: N/A: no terminal surface changes.
- CLI flags, slash commands and pipe mode: N/A: no changes.
- Desktop app and iOS / Android wrappers: desktop web surface follows the same plugin behavior; phone wrappers remain blocked on plugin loading.
- Agents and hub: no new tool, prompt, skill or hub operation; a remote session runs on its selected daemon.
- Engine routes and hook events: use the authenticated session bridge; no new hook event is specified. Existing plugin event streams must not be confused with Git hooks.

## What people see
Place a new Commit, Push and Open PR button beside Commit in Changes. While running, show a busy mark on the Files toggle at narrow widths, and pass column visibility to the panel’s `active` property. Review body shows the branch, target, every staged path, the staged summary sent to Utility when generating a branch name, and the title, body and branch sent to the host. Action and confirmation title and button: “Commit, Push and Open PR”; “Cancel”. Steps: “Creating Branch”, “Committing”, “Pushing”, “Creating PR”, “Opening PR”. Output: “Git Hook Output”; empty: “No hook output yet.” Error: “Action stopped. Review completed steps before retrying.” Push failure: “Failed to push. The commit was kept.” Uncertain push: “The push may have completed. Check the remote before retrying.” Resume: “Check the completed steps before continuing.”

## Contract
The bundled first-party web plugin calls only the session-code `git` operation (`/api/git`) with exactly the names in `ACTIONS` and `GIT_READ_ACTIONS` in `kollabor/code_service/git.py`, plus the existing file-tree status read. It cannot use this bridge for file writes or terminal calls. This scope prevents mistakes by first-party code, not malicious plugin code; third-party sandboxing is out of scope. Git runs on the selected daemon, never in an engine-local process (`kollabor/code_service/__init__.py:119`, `packages/kollabor-engine/src/kollabor_engine/routes/code.py:227`).

After specs 02, 04 and 05, the panel calls separate daemon actions in order: `create_branch {name}` when needed, `commit_checked`, existing `push`, and `create_pr` from spec 05. Add `create_branch` and `commit_checked` to `ACTIONS`. `create_branch` runs `git switch -c <name>` under the repository lock. There is no run store or event stream: `code_call` returns one reply (`kollabor/state/interface.py:270`). After reload or failure, inspect Git and PR state before continuing. Never automatically retry an uncertain write; if the result cannot be established, stop and ask the person to inspect Git.

Bind confirmation to reviewed staged paths, the in-memory hash of `git diff --cached --raw -z` as `expectedIndex`, and HEAD OID as `expectedHead`. Use the new action `commit_checked` so an older daemon returns `unknown_action` and the panel shows the existing restart message. Under the repository lock, recheck HEAD and workspace policy, run `git hook run pre-commit` and `git hook run commit-msg -- <message-file>`, then `git write-tree`, then recompute the staged fingerprint. If it differs from `expectedIndex`, refuse with 409 `index_changed`: “The staged files changed, possibly by a hook. Review them again.” Run `git commit-tree <tree> -p <expectedHead>` with the message file, then `git update-ref HEAD <new> <expectedHead>`; if Git refuses, return 409 `head_moved`. Then run `git hook run post-commit` and return the new commit OID. The checked tree is committed even if the index changes later. After a lost response, the commit landed if and only if HEAD's parent is `expectedHead` and `HEAD^{tree}` is the checked tree. Every Git write in a worktree marked as from a PR runs with `-c core.hooksPath=<empty dir>` until the folder is trusted (#3093).

Commit gets 300 seconds and returns hook stdout and stderr in its response within the 512 KiB cap, including failure output. Show it as plain text in a collapsible Git Hook Output block with a scrollable maximum height; preserve a minimum height for the file list. Push with pre-push hooks gets 300 seconds and PR calls get 60 seconds; reads get 30 seconds. On timeout refresh and reconcile; a push may have completed. Ordinary commit and push run the person’s hooks without a separate approval gate, except in untrusted PR worktrees. Never interpolate shell.

Add POST read `generate_branch_name {remote, stagedSummary}` returning `{branch}` to `ACTIONS` and `GIT_READ_ACTIONS`. For the default branch, generate a proposed name from the bounded staged summary using the session daemon Utility profile; show it for review before creating or switching the branch. The session daemon resolves Utility and calls the provider as in spec 02; the web UI never holds provider settings. Validate it as a Git ref, check for collisions, and create and switch atomically with `create_branch {name}`. Do not port naming mode, prefix or instruction settings. Add `default_branch` as a GET read to both read allowlists; validate the selected configured remote and read `refs/remotes/<remote>/HEAD`. Stop if unknown. New error codes: `index_changed` and `head_moved` (409), `default_branch_unknown` (409), `branch_exists` (409). Render branch names and PR text as text, never HTML.

All new actions raise `GitRequestError(status, code, message)`; reuse `git_failed`, `git_timeout`, `unknown_action` and existing policy refusals. A `400 unknown_action` hides that feature control and shows “Restart this agent to use Commit, Push and Open PR.” No capability handshake. Git and hook output can contain secrets: show it only in this session’s panel and never log it. Send it to a model only for generation described in specs 02 and 04, or the confirmed review in spec 20. No redaction is promised. On timeout stop the process group with SIGTERM, then SIGKILL after 2 seconds; never delete `.git/index.lock`. If a later write fails on the lock, show “Git left a lock file. Remove .git/index.lock if no other Git command is running.”

Reference implementation: T3-derived Marcode provides the control (`apps/web/src/components/GitActionsControl.tsx:1109`), stacked workflow (`apps/server/src/git/GitManager.ts:4591`), RPC (`packages/contracts/src/rpc.ts:2058`) and branch generation (`apps/server/src/git/GitManager.ts:2784`). Port ordered steps and progress; drop the event stream, thread-specific wiring and provider-specific models.

## Configuration
No new feature setting. The global App Settings > Plugins switch controls availability; the owner requires its default to be on. Read-only and outside-workspace policy remain existing agent settings (`kollabor/code_service/settings.py:20`, `kollabor/code_service/settings.py:77`). Timeouts, output caps and safe Git flags are fixed code limits to keep behavior predictable. App Settings > Plugins controls the plugin.

## Packaging
Bundled Git plugin, on by default, with its entry in the current Git location and a switch in App Settings > Plugins (Owner, 2026-12-20; #1673). #1673 must deliver: bundled web package lifecycle, editor-hosted contribution, selected workspace, session and visibility, session-daemon transport, visibility-aware refresh and retained lifecycle. Preserve editor callbacks for panel parity and validate folders at the daemon boundary. The phone app does not load plugin code today (`packages/kollabor-webui/frontend/src/plugins/loader.ts:888`); phone access is blocked until that separate capability exists.

## Security and privacy
Git fetch, pull and push use the daemon user’s Git credential helper or SSH agent. Kollab does not store, read or send Git credentials. GitHub PR reads and creates use the daemon user’s GitHub CLI login on the daemon; its token never reaches the engine or browser. Only github.com remotes covered by that login are supported. Without `gh` or a login, show “Sign in with the GitHub CLI on this computer”.

Use the selected session's daemon and existing workspace validation, read-only and outside-workspace gates (`kollabor/code_service/git.py:571`, `kollabor/code_service/settings.py:77`). Authenticate every request; never accept a shell command or arbitrary remote URL from the browser. Do not log credentials, diffs, generated text, hook output, or provider tokens. Transport only the necessary data; the relay can observe routing and encrypted traffic metadata, and plaintext only if its actual transport terminates encryption; verify the deployed transport before claiming stronger privacy.

Generation sends bounded repository content to the configured Utility provider only after the person requests it; PR submission sends reviewed text and branch metadata to the selected host. Git hooks may expose local output, so treat it as sensitive and render it as text.

## Scenarios
- If on the default branch and a valid name is available, then create and switch to a feature branch; if default branch is unknown or name invalid, then stop before changes.
- If commit succeeds and push fails, then retain the commit and stop; if push succeeds, then create the PR.
- If the connection drops and the outcome is uncertain, then reconcile before resume; if a PR already exists, then show it rather than create a duplicate.

## Failure modes
1. Missing staged files: stop before writing.
2. Invalid or colliding generated name: request retry without switching.
3. Hook fails: show returned output and stop.
4. Push rejected: retain commit and report.
5. PR host rejects: retain branch and push.
6. Lost response: reconcile before retry.
7. Provider failure: stop without branch creation.
8. Read-only or outside-workspace denial: stop.
9. Unsafe PR URL: do not open.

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
- Feature web file: `bundles/plugins/git/web/src/stacked-action.tsx`. Generation and PR features share contracts; spec 03 waits for specs 02, 04 and 05, and spec 04 integrates with the form in 05. Implement the host bridge on the selected daemon; no engine-local Git shortcut.

## Test plan
Test hook index changes, checked-tree binding, compare-and-swap failure, lost-response reconciliation, untrusted PR worktree hooks, and locked branch creation. Test folder changes clear drafts and disable actions until the new status loads. Test Dismiss and Retry, and linked-worktree writes under the common-directory lock.

Verify the bridge rejects file writes and terminal calls; test keyboard row actions, visible labels, error persistence and the 390 px touch targets.

Red-first: `tests/unit/test_issue_<N>_git_stacked_action.py` and `packages/kollabor-webui/frontend/tests/git-stacked-action-<N>.test.tsx`. Cover each scenario and failure above with deterministic fixtures.

Start with failing tests; use fake providers, local Git repositories and fake host responses, never the internet. Run every new or changed Python file in a required CI suite 20 times; any non-quarantined failure blocks the PR. Verify read-only and outside-workspace rules, selected remote session, hidden/disabled state, stale responses, keyboard and screen reader labels. Live proof: desktop web at 1280, 820 and 390 px; after phone plugin loading ships, repeat on a phone over PhoneLink. Sweep existing stage, commit, push, branch, log and stash behavior. Create and run a JSON tmux verification spec as required by `CLAUDE.md:256`; also verify the web UI in a browser. An independent reviewer runs ui-slop-review on screenshots at 1280, 820 and 390 px before merge.

## Measuring success
Kollab has no usage telemetry yet (#421), so success is measured on fixtures, not counted in the field. A desktop run against a fixture repository and a local bare remote with a fake PR host, repeated 20 times per path: the clean path reaches Open PR; a failing pre-commit hook stops at Commit with its output shown; a rejected push stops at Push with the commit kept. Target 20 of 20 per path, and zero force pushes in the remote's reflog.

## Docs, site and changelog
Update `docs/features/code-shell.md` with behavior and limits, and its `docs/reference/agent-guide/components.md` entry if the contract changes. Update in-app Learn/help and What's New if they describe Git. README, CLAUDE.md, landing page, site docs, screenshots and demo video: review for affected claims; update only if affected. Add `changes/<N>.added.md`; do not edit the release changelog.

## Open questions
None.
