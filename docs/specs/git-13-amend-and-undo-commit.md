# feat(webui): amend and undo the last commit

Issue: parent #3068 (own issue filed after review)  
Status: Draft  
Owner: Web UI  
Priority score: 4 | Blocks go-live: no

## Problem
Commit requires a message and commits the index (`kollabor/code_service/git.py:564`); the action table has no amend or undo action (`kollabor/code_service/git.py:407`). Frequency is unmeasured. Assumption: people sometimes need to correct their most recent commit.

## Goal and non-goals
Amend the current last commit with staged changes and an editable message, or undo it while keeping all its changes staged and preserving the working tree. No force push, merge/root commit rewrite, or detached HEAD. Publication checks cannot see unconfigured remotes.

## Value and priority
| Factor | Scale | Score | Why |
|---|---|---:|---|
| Value | 1 nice to have, 3 removes a real pain, 5 unlocks something people cannot do today | 4 | Removes a Git workflow limitation. |
| Reach | 1 rare or few people, 3 weekly, 5 every day for most people | 3 | Estimated weekly use by people editing code. |
| Confidence | 1 a guess, 2 some evidence, 3 measured or asked for by people who use it | 2 | Owner requested the capability; usage is unmeasured. |
| Effort | 1 under a day, 2 a few days, 3 a week, 5 several weeks, 8 a month or more | 5 | Requires backend and editor or panel work. |
| Upkeep | 0 none, 1 some ongoing care, 2 needs regular attention or on-call | 1 | Git edge cases need ongoing care. |

Priority score = 4 x 3 x 2 / (5 + 1) = 4.

## User experience
Choose **Amend Last Commit** to load the last message and confirm replacement, or **Undo Last Commit** to preview its hash and confirm. Permit only a normal single-parent commit on a branch after fetching its upstream remote, or every configured remote if there is no upstream, and checking that HEAD is absent from every remote-tracking ref. If any fetch fails, refuse with “Could not confirm the commit is unpublished.” A repository with no remotes is allowed. This cannot detect pushes to remotes not configured here. Require a clean index for undo; leave unstaged work untouched.

Desktop request budget: One preview after opening either dialog; one mutation on confirmation. Preview response cap 64 KiB; mutation hook output is capped at 512 KiB per stream, plus response framing; status returns with mutation. These are proposed caps, not measurements. Existing status polling is one request every 5 seconds while the panel is active and idle; it stops when hidden (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:19`, `packages/kollabor-webui/frontend/src/hooks/use-sequential-poll.ts:12`). Stash has separate polling (`packages/kollabor-webui/frontend/src/components/code/git/stash-selector.tsx:869`). The native phone app does not load plugin code today (`packages/kollabor-webui/frontend/src/plugins/loader.ts:888`): native phone budget is 0 and this feature is unavailable there until plugin support exists; measure the PhoneLink browser separately.

Every row action is an always-rendered real button, reachable by Tab, with an accessible name including the item. This fixes hover-only and mouse-only behavior during the plugin move. Disabled actions remain focusable with `aria-disabled` and a visible, referenced reason. Focus indicators meet 3:1 contrast and status text 4.5:1 in both themes. New touch targets are at least 44 × 44 CSS pixels.

## Surfaces
- Web UI: at 1280 and 820 px use the existing Git sidebar and editor; below 640 px use the toggle-opened sidebar overlay, up to 280 px wide, over the editor (`packages/kollabor-webui/frontend/src/components/code/floating-sidebar.tsx:79`); it offers the same Git actions and editor access. Native phone: unavailable under the current plugin loader; measure the PhoneLink browser separately.
- TUI: N/A: no terminal UI changes.
- CLI, slash commands, pipe: N/A: no interface changes.
- Desktop app: same web UI when plugin loading is available; iOS and Android wrappers: unavailable until their plugin loader supports it.
- Agents and hub: N/A: no new agent tool, prompt or skill; remote sessions execute on their owning daemon.
- Engine routes and hook events: use the existing session code route; no new hook event is required. Existing forwarding is in `packages/kollabor-engine/src/kollabor_engine/routes/code.py:227`.

## What people see
Placement: **Amend Last Commit** and **Undo Last Commit**: Changes header; each opens its own confirmation dialog.

Amend confirmation: “Replace the last commit with the staged changes and this message?” Undo confirmation: “Move the branch back one commit and keep its changes staged?” Buttons: **Amend Last Commit**, **Undo Last Commit**, **Cancel**. Loading: “Checking last commit…”. Empty: “No commit to change.” Error: “Could not change the last commit. Check the repository before retrying.” Published: “This commit may have been published. It cannot be changed here.” Stale: “The branch or index changed. Review the commit again.” Timeout: “Git timed out; the change may have happened. Refresh to check before retrying.” Lost response or cancellation: “Outcome unknown. Refresh to check before trying again.” Root or merge: “This commit cannot be changed here.” Detached: “Switch to a branch before changing this commit.” Shallow: “The parent commit is unavailable.” Dirty index on undo: “Unstage changes before undoing this commit.” Read-only: “This repository is read-only.” Outside workspace: “Open the repository root before changing this commit.” Fetch failure: “Could not confirm the commit is unpublished.”

## Contract
`last_commit_preview` returns `{head, parent, branch, message, indexTree, eligible, reason}`. `amend_last` takes `{head, branch, indexTree, message}`; `undo_last` takes `{head, branch, indexTree}`. Derive the parent on the daemon and validate it as a commit ID (`kollabor/code_service/git.py:215`). Fetch the upstream remote, or every configured remote if no upstream; refuse on any fetch failure, and refuse if HEAD is in any remote-tracking ref. No remotes is allowed. Fetch uses the daemon user's Git credentials and a 60-second network timeout. Revalidate policy and the previewed branch, HEAD and index tree under the repository lock. Refuse a subfolder unless outside-workspace policy permits it.

Amend runs `git commit --amend -m <message>` with normal hooks and a 300-second timeout. Capture hook output within the existing 512 KiB cap (`kollabor/code_service/git.py:30`) and show it in **Git Hook Output**. After amend, compare the new commit parent with the previewed parent; if different, report “History changed during amend” with both commit IDs and do not retry. Undo requires the index equal HEAD, then uses a soft reset to the daemon-derived parent, keeping index and working tree. The repository lock does not exclude external writers: they can change HEAD or index between checks and the Git operation; the reviewed tree and ref are not atomic against them. Return new HEAD and status; never automatically retry a write.

The panel UI lives in the bundled Git plugin (`bundles/plugins/git/web/`, see `docs/specs/git-plugin.md`). The Git operations are new actions in the core daemon service `kollabor/code_service/git.py` (its `ACTIONS` table at `kollabor/code_service/git.py:407`), reached through the plugin's scoped session-code bridge from #1673; that spec keeps daemon Git in core and allows no engine-local Git process. Existing `/api/git` aliases session requests and carries the selected `codeRoot` (`packages/kollabor-webui/frontend/src/lib/code-fetch.ts:44`); daemon validates it and applies read-only gates (`kollabor/code_service/__init__.py:51`, `kollabor/code_service/__init__.py:109`). Register `last_commit_preview` in `GIT_READ_ACTIONS` (`kollabor/code_service/__init__.py:31`), and writes as writes; use POST for new actions and leave the engine GET allowlist unchanged; preserve literal path and workspace checks. The bridge allows only the `git` operation with actions in `ACTIONS`, plus the existing file-tree status read; it cannot call file writes or terminal operations. The bundled plugin is first-party code in the web page; this scope prevents mistakes, not malicious plugin code. Third-party sandboxing is out of scope. On `400 unknown_action` for a new action, hide that feature’s control and show “Restart this agent to use <Feature>.” Do not add a capability handshake. All proposed contracts are new, not existing APIs.

Render Git text and hook output as plain text, never HTML or Markdown; do not construct links from Git strings. Provide a polite status region and an alert region for failures. Reads use the existing 30-second timeout (`kollabor/code_service/git.py:29`). New actions raise `GitRequestError(status, code, message)` (`kollabor/code_service/git.py:46`). Reuse `unknown_action` 400, `read_only` and `git_read_only` 403, `path_outside_workspace` 403, `git_failed` 409 or 502 as appropriate, `git_output_too_large` 413 and `git_timeout` 504. New codes: `invalid_input` 400, `stale` 409, `unsupported` 422, `published` 409, `publication_unknown` 409 and `history_changed` 409. On timeout send SIGTERM to the Git process group, then SIGKILL after 2 seconds; never delete `.git/index.lock`. If a later write hits the lock, show “Git left a lock file. Remove .git/index.lock if no other Git command is running.” On timeout, cancellation or lost response, treat a mutation outcome as unknown, refresh status before reporting it and never retry automatically. Git and hook output stays in this session’s panel, is never logged, and reaches a model only after confirmation in spec 20; do not promise redaction.

## Configuration
No new feature setting. The bundled plugin uses `plugins.git.enabled`, default true, saved globally through Settings > Plugins; #1673 must implement its packaged web lifecycle (`packages/kollabor-plugins/src/kollabor_plugins/settings.py:234`, `docs/specs/git-plugin.md:68`). Existing daemon `read_only`, `git.read_only`, and `git.allow_outside_workspace` policies apply (`kollabor/code_service/settings.py:28`, `kollabor/code_service/settings.py:46`). Bounds and confirmation behavior stay fixed in code for predictable behavior. Generated text is out of scope; any future generated text uses Settings > Providers > Profiles > Utility, resolved through `packages/kollabor-ai/src/kollabor_ai/jobs.py:82`, never a hardcoded model.

## Packaging
Bundled Git plugin, default on, disabled via Settings > Plugins, with its entry at today’s Git location: Owner, 2026-12-20. This feature depends on the plugin lifecycle, editor host and session-code bridge in #1673. See `docs/specs/git-plugin.md:72`. #1673 is a prerequisite. Shared daemon and editor facilities remain core; feature behavior belongs to the plugin.

## Security and privacy
Requests cross the authenticated web-to-engine-to-session-daemon boundary. Validate session ownership, selected folder and every path on the owning daemon. Apply existing read-only and outside-workspace gates; use argument arrays and never execute client-supplied shell. Git data may contain sensitive filenames, author names and source text; do not log payloads; only spec 20 may send Git output to a model after the person confirms. Relay traffic carries the existing session transport; do not assume its encryption or visibility properties without verifying that transport.

## Scenarios
- If a local single-parent commit and staged edits exist, then amend replaces it after confirmation.
- If a local commit and a clean index exist, then undo moves the branch to its parent and stages its changes.
- If a commit is reachable from a remote-tracking ref or publication cannot be ruled out, then refuse both operations.
- If HEAD or index changes after preview and confirmation arrives, then reject without intentional mutation.

## Failure modes
1. Published or uncertain publication: refuse.
2. Root, merge, detached or shallow commit: refuse.
3. Unclean index on undo: refuse.
4. Read-only or outside-workspace policy: refuse.
5. Git hooks, signing or index lock fail: report and leave state for inspection.
6. Timeout or concurrent write: report outcome unknown and inspect before retry.

## Decisions
- Owner, 2026-12-20: package in the bundled Git plugin, enabled by default in the existing location, so the feature follows the panel.
- Owner, 2026-12-20: generated text uses the Utility profile; this spec does not generate text.
- Spec proposal: fail closed on stale or unsupported state to protect repository data. Remote-tracking refs cannot prove a commit was never published to an untracked remote; the guarantee is limited to locally known refs. This feature makes no generated text; any future generation must use Utility.

## Build plan
1. #1673 must deliver: plugin lifecycle, editor host callbacks, session-code bridge and the Git panel move. Follow the build order in `docs/specs/git-plugin.md`: #3065, #1673, then features by priority; one lane at a time owns `git.py` and each starts from the merged previous lane. Wait for its contracts; no file scope is claimed here. Show a mockup and obtain owner approval before UI implementation.
2. Backend lane owns `kollabor/code_service/__init__.py`, `kollabor/code_service/git.py` and `tests/unit/test_issue_<N>_amend_and_undo_commit.py`: implement the bounded operation and red-first service tests. Wait for lane 1.
3. UI lane owns `bundles/plugins/git/web/src/git-rewrite.tsx` and `packages/kollabor-webui/frontend/tests/amend-and-undo-commit-<N>.test.tsx`: implement controls, state, accessibility and red-first tests. Wait for lane 1; coordinate the contract with lane 2. These two lanes share no files.
4. Integration lane owns `bundles/plugins/git/web/src/index.tsx`, `bundles/plugins/git/kollab-plugin.json`, `docs/features/code-shell.md`, and `changes/<N>.added.md`: wire contributions and docs after lanes 2 and 3. The source entry matches `bundles/plugins/hello/web/vite.config.mjs:6`; reconcile the shared plugin spec before implementation. Serialize shared backend and integration files across feature lanes; file the feature issue before work starts. Implementation handoff must include `bundles/skills/kollab-development/SKILL.md`.

## Test plan
Write red-first tests in `tests/unit/test_issue_<N>_amend_and_undo_commit.py` and `packages/kollabor-webui/frontend/tests/amend-and-undo-commit-<N>.test.tsx`; cover amend message and staged tree, hook execution and output, parent mismatch with both IDs, soft undo, dirty index, refs, fetch failure, detached and merge, concurrent changes, policy. Run the changed Python test file 20 times for the required gate. Verify desktop at all three widths, keyboard and screen reader, local and remote daemons, disable/re-enable, workspace switching and existing Git flows. Live proof on desktop; on phone confirm plugin absence, then repeat full interaction only once phone plugin support exists. Include an XSS-subject fixture and verify plain-text rendering. An independent reviewer checks the exact final head; an independent visual reviewer checks screenshots at all three widths. Tmux spec: N/A: TUI is not touched.

## Measuring success
In a fixture repository, target 100% correct results across 20 repeated representative operations on desktop, with zero unintended file or index changes. Record results manually; no telemetry is collected (#421).

## Docs, site and changelog
- Repository: update `docs/features/code-shell.md`; README, `docs/reference/agent-guide/`, and CLAUDE.md only if their current contracts change.
- In app: update contextual help and Learn topic if one covers Git; What's New links to the changelog.
- kollabor.ai: update docs and screenshots when the feature ships; landing page and demo video are N/A unless they show this workflow.
- Add `changes/<N>.added.md`; only release work edits the consolidated changelog.

## Open questions
None.
