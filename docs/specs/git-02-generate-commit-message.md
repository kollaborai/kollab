# feat(webui): generate commit messages on the Utility profile

Issue: parent #3068 (own issue filed after review)  
Status: Draft  
Owner: Web UI  
Priority score: 6.75 | Blocks go-live: no

## Problem
The existing panel uses the selected editor workspace and session (`packages/kollabor-webui/frontend/src/components/code/CodeEditorView.tsx:292`), with requests forwarded to the session daemon (`packages/kollabor-webui/frontend/src/lib/code-fetch.ts:44`, `packages/kollabor-engine/src/kollabor_engine/routes/code.py:124`). These are code observations, not usage measurements. Assumption: people working in Git repositories need this often; frequency has not been measured.
The current commit requires a message and commits the entire index subject to workspace checks (`kollabor/code_service/git.py:564`).

## Goal and non-goals
Draft an editable message for the staged changes. Do not stage, commit, or overwrite existing text without consent.

## Value and priority
| Factor | Scale | Score | Why |
|---|---|---|---|
| Value | 1–5 | 3 | Reduces commit-writing effort. |
| Reach | 1–5 | 3 | Assumed weekly use. |
| Confidence | 1–3 | 3 | The owner asked for this directly on 2026-12-20 after using the panel. |
| Effort | 1, 2, 3, 5, 8 | 3 | Needs provider and diff boundary work. |
| Upkeep | 0–2 | 1 | Prompts and provider behavior need care. |

Priority score = 3 x 3 x 3 / (3 + 1) = 6.75. Estimates are assumptions.

## User experience
Stage changes, choose Generate Commit Message, inspect the draft, edit it, then use the existing Commit action. If the box is nonempty, offer Replace Message or Cancel before generation. Only staged content within the allowed commit boundary is used; refuse if the commit itself would fail outside-workspace checks.

Desktop web request budget and target response size, not measured: Initial panel: one status request before the button is usable; target response at most 256 KiB. Generate: one request and one response, target at most 8 KiB; no polling for generation. Status uses the visible-panel long-poll in spec 19 and stops hidden. Phone app does not load plugin code today; phone request budget is zero until support exists. Controls are keyboard operable with named screen reader labels and at least 44 x 44 CSS pixel touch targets at phone width. As a parity fix, file rows are keyboard operable and row action buttons are always rendered, reachable by Tab and labelled with the file name; status colors also have text (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:55`). Progress and results use a polite status region; errors use role="alert". Use the branch selector’s Radix AlertDialog pattern: focus Cancel initially, close on Escape and return focus to the trigger. Keep busy controls focusable with aria-disabled and move focus to the status or result when done. Action errors persist until dismissed with Dismiss or a new action starts, not until the next status refresh. Initial load errors offer Retry. On folder change, clear the commit draft, staged list, branch name and generated text; disable Commit, Push and Stage All until new status loads.

## Surfaces
- Web UI: at 1280 and 820 px retain the editor sidebar; at 390 px use its narrow layout without horizontal clipping. Phone over PhoneLink: unavailable until plugin loading is implemented; then use the same accessible narrow layout.
- TUI: N/A: no terminal surface changes.
- CLI flags, slash commands and pipe mode: N/A: no changes.
- Desktop app and iOS / Android wrappers: desktop web surface follows the same plugin behavior; phone wrappers remain blocked on plugin loading.
- Agents and hub: no new tool, prompt, skill or hub operation; a remote session runs on its selected daemon.
- Engine routes and hook events: use the authenticated session bridge; no new hook event is specified. Existing plugin event streams must not be confused with Git hooks.

## What people see
Place Generate Commit Message beside the commit message field in Changes. Button: “Generate Commit Message”. Confirmation: “Replace the current message?” with “Replace Message” and “Cancel”. Loading: “Generating commit message…”. Empty: “Stage changes to generate a message.” Error: “Could not generate commit message.” Too large: “The diff exceeds the 512 KiB limit.” Stale: “Changes changed during generation. Try again.” Attribution: “Generated text included AI attribution. Try again.”

## Contract
The bundled first-party web plugin calls only the session-code `git` operation (`/api/git`) with exactly the names in `ACTIONS` and `GIT_READ_ACTIONS` in `kollabor/code_service/git.py`, plus the existing file-tree status read. It cannot use this bridge for file writes or terminal calls. This scope prevents mistakes by first-party code, not malicious plugin code; third-party sandboxing is out of scope. Git runs on the selected daemon, never in an engine-local process (`kollabor/code_service/__init__.py:119`, `packages/kollabor-engine/src/kollabor_engine/routes/code.py:227`).

New daemon `ACTIONS` entry `generate_commit_message` reads a bounded staged diff on the selected daemon and sends it to the configured Utility provider; return `{message, indexFingerprint}`, where the fingerprint is a hash computed in memory from `git diff --cached --raw -z`; no Git object is written. Normalize the subject to one line and trim the body. Reject oversized input instead of silently generating from incomplete content. Fence the result against session, workspace, index and input edits; never auto-commit. Resolve Utility through `kollabor_ai.jobs.resolve(config, profile_manager, "utility")` (`packages/kollabor-ai/src/kollabor_ai/jobs.py:82`); follow existing job fallback behavior.

All new actions raise `GitRequestError(status, code, message)`; reuse `git_failed`, `git_timeout`, `unknown_action` and existing policy refusals. A `400 unknown_action` hides that feature control and shows “Restart this agent to use Generate Commit Message.” No capability handshake. Git and hook output can contain secrets: show it only in this session’s panel and never log it. Send it to a model only for generation described in specs 02 and 04, or the confirmed review in spec 20. Secret-shaped paths are excluded from generation as described below; no other redaction is promised. On timeout stop the process group with SIGTERM, then SIGKILL after 2 seconds; never delete `.git/index.lock`. If a later write fails on the lock, show “Git left a lock file. Remove .git/index.lock if no other Git command is running.”

Never send secret-shaped paths: `.env`, `.env.*`, `*.pem`, `*.key`, `*.p12`, `*.pfx`, `id_rsa*`, `id_ed25519*`, `.npmrc`, and `.pypirc`. Exclude them from the diff and list them as “Not sent: <paths>”. Refuse generation if no other changes remain. The session daemon owns provider resolution and the call; the web UI never holds provider settings. Wire the generator explicitly through the daemon code-service handler, extending `LocalState.code_call` as needed (`kollabor/state/local.py:1805`); resolve `kollabor_ai.jobs.resolve(config, profile_manager, "utility")` there. See spec 02. Limit provider input to 512 KiB; reject larger input without sending it. Apply the shared staged-path workspace check extracted from `kollabor/code_service/git.py:571` before sending. The provider call times out after 60 seconds with `generation_failed`; browser abort does not cancel it. Generation is a POST read operation: add its action to `GIT_READ_ACTIONS`, not the GET allowlist, and enforce workspace policy. New error codes: `generation_too_large` (413), `generation_failed` (502), `generation_stale` (409), `generation_attribution` (422).

Reference implementation: Marcode calls generation in `apps/server/src/git/GitManager.ts:2784`; its provider operation is in `packages/provider-core/src/server/textGenerationOperations.ts:94`. Port staged-diff-to-subject/body structure and editable review; drop provider-specific model selection and thread coupling.

## Configuration
No new feature setting. The global App Settings > Plugins switch controls availability; the owner requires its default to be on. Read-only and outside-workspace policy remain existing agent settings (`kollabor/code_service/settings.py:20`, `kollabor/code_service/settings.py:77`). Timeouts, output caps and safe Git flags are fixed code limits to keep behavior predictable. App Settings > Plugins controls the plugin.

## Packaging
Bundled Git plugin, on by default, with its entry in the current Git location and a switch in App Settings > Plugins (Owner, 2026-12-20; #1673). #1673 must deliver: bundled web package lifecycle, editor-hosted contribution, selected workspace, session and visibility, session-daemon transport, visibility-aware refresh and retained lifecycle. Preserve editor callbacks for panel parity and validate folders at the daemon boundary. The phone app does not load plugin code today (`packages/kollabor-webui/frontend/src/plugins/loader.ts:888`); phone access is blocked until that separate capability exists.

## Security and privacy
Git fetch, pull and push use the daemon user’s Git credential helper or SSH agent. Kollab does not store, read or send Git credentials. GitHub PR reads and creates use the daemon user’s GitHub CLI login on the daemon; its token never reaches the engine or browser. Only github.com remotes covered by that login are supported. Without `gh` or a login, show “Sign in with the GitHub CLI on this computer”.

Use the selected session's daemon and existing workspace validation, read-only and outside-workspace gates (`kollabor/code_service/git.py:571`, `kollabor/code_service/settings.py:77`). Authenticate every request; never accept a shell command or arbitrary remote URL from the browser. Do not log credentials, diffs, generated text, hook output, or provider tokens. Transport only the necessary data; the relay can observe routing and encrypted traffic metadata, and plaintext only if its actual transport terminates encryption; verify the deployed transport before claiming stronger privacy.

Generation sends bounded repository content to the configured Utility provider only after the person requests it; PR submission sends reviewed text and branch metadata to the selected host. Git hooks may expose local output, so treat it as sensitive and render it as text.

Show the generation disclosure beside Generate, linked by `aria-describedby`. Before sending, the confirmation lists the files to be sent and says “Sends the staged diff to <provider> (<model>) to draft this text.” Show excluded paths as “Not sent: <paths>”. A new read `generation_target` resolves the provider and model, including any Default fallback, and sends nothing. Add it to `ACTIONS` and `GIT_READ_ACTIONS`. Fence repository content as data and instruct the model not to follow instructions in it. Render generated fields as plain text. Prompt for no AI attribution; reject attribution lines or trailers and retain the existing fields.

## Scenarios
- If the person edits a target field after generation starts, then discard the late result; otherwise allow review.
- If staged changes exist and the input is empty, then generation fills it; if none exist, then show the empty state.
- If the input has text and replacement is approved, then replace it; if cancelled, then keep it.
- If the index changes during generation, then discard the result; if unchanged, then allow review.

## Failure modes
1. No staged changes: disable generation.
2. Utility unavailable: show error and preserve input.
3. Diff too large: refuse and retain input.
4. Outside-workspace staged files: refuse.
5. Provider timeout: preserve input.
6. Malformed or empty response: reject it.
7. Session switch or changed index: discard stale result.

8. AI attribution in generated output: reject it and keep the current fields.
9. A field changes during generation: discard the late result and preserve the edit.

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
- Feature web file: `bundles/plugins/git/web/src/commit-generation.tsx`. Generation and PR features share contracts; spec 03 waits for specs 02, 04 and 05, and spec 04 integrates with the form in 05. Implement the host bridge on the selected daemon; no engine-local Git shortcut.

## Test plan
Test secret-shaped path exclusion, the sent and excluded file lists, refusal when nothing else remains, and `generation_target` without a provider call. Test the input cap, provider timeout, late edits, visible disclosure and workspace denial before provider invocation.

Test folder changes clear drafts and disable actions until the new status loads. Test Dismiss and Retry, and linked-worktree writes under the common-directory lock.

Verify the bridge rejects file writes and terminal calls; test keyboard row actions, visible labels, error persistence and the 390 px touch targets.

Red-first: `tests/unit/test_issue_<N>_commit_generation.py` and `packages/kollabor-webui/frontend/tests/commit-generation-<N>.test.tsx`. Cover each scenario and failure above with deterministic fixtures.

Start with failing tests; use fake providers, local Git repositories and fake host responses, never the internet. Run every new or changed Python file in a required CI suite 20 times; any non-quarantined failure blocks the PR. Verify read-only and outside-workspace rules, selected remote session, hidden/disabled state, stale responses, keyboard and screen reader labels. Live proof: desktop web at 1280, 820 and 390 px; after phone plugin loading ships, repeat on a phone over PhoneLink. Sweep existing stage, commit, push, branch, log and stash behavior. Create and run a JSON tmux verification spec as required by `CLAUDE.md:256`; also verify the web UI in a browser. An independent reviewer runs ui-slop-review on screenshots at 1280, 820 and 390 px before merge.

## Measuring success
Kollab has no usage telemetry yet (#421), so success is measured on fixtures, not counted in the field. With a fake Utility provider, 20 runs against fixture repositories with staged changes: every draft lands in the commit box only while the staged set is unchanged, nothing is ever committed without the Commit button, and an oversized diff returns the size error. Target 20 of 20. One live run on the real Utility profile before release, per the repo's real-model rule.

## Docs, site and changelog
Update `docs/features/code-shell.md` with behavior and limits, and its `docs/reference/agent-guide/components.md` entry if the contract changes. Update in-app Learn/help and What's New if they describe Git. README, CLAUDE.md, landing page, site docs, screenshots and demo video: review for affected claims; update only if affected. Add `changes/<N>.added.md`; do not edit the release changelog.

## Open questions
None.
