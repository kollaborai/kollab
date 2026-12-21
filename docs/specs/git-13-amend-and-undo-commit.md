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
Choose **Amend Last Commit** to load the last message and confirm replacement, or **Undo Last Commit** to preview its hash and confirm. Permit only a normal single-parent commit on a branch after fetching every configured remote, and checking that HEAD is absent from every remote-tracking ref. If any fetch fails, refuse with “Could not confirm the commit is unpublished.” A repository with no remotes is allowed. This cannot detect pushes to remotes not configured here. Require a clean index for undo; leave unstaged work untouched.

Desktop request budget: One preview after opening either dialog; one mutation on confirmation. Preview response cap 64 KiB; mutation hook output is capped at 512 KiB per stream, plus response framing; status returns with mutation. These are proposed caps, not measurements. Today status polls every 5 seconds while active (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:19`). Spec 19 replaces this with one `status_wait` long-poll at a time, held up to 25 seconds, at most three idle requests per minute, stopped when hidden. Stash has separate polling (`packages/kollabor-webui/frontend/src/components/code/git/stash-selector.tsx:869`). The native phone app does not load plugin code today (`packages/kollabor-webui/frontend/src/plugins/loader.ts:888`): native phone budget is 0 and this feature is unavailable there until plugin support exists; measure the PhoneLink browser separately.

Every row action is an always-rendered real button, reachable by Tab, with an accessible name including the item. This fixes hover-only and mouse-only behavior during the plugin move. Disabled actions remain focusable with `aria-disabled` and a visible, referenced reason. Use full-opacity `--foreground` for focus, never `ring-ring/50`; focus indicators meet 3:1 contrast and status text 4.5:1 in both themes. Dialog and 390 px overlay touch targets are at least 44 × 44 CSS pixels; in a 180–280 px sidebar controls are at least 24 × 24 px, with truncated paths available in a tooltip. Changed-file rows are real buttons; Enter opens the diff. Place row actions beside, never inside, that button (#1673).

## Surfaces
- Web UI: at 1280 and 820 px use the existing Git sidebar and editor; below 640 px use the toggle-opened sidebar overlay, up to 280 px wide, over the editor (`packages/kollabor-webui/frontend/src/components/code/floating-sidebar.tsx:79`); it offers the same Git actions and editor access. Native phone: unavailable under the current plugin loader; measure the PhoneLink browser separately.
- TUI: N/A: no terminal UI changes.
- CLI, slash commands, pipe: N/A: no interface changes.
- Desktop app: same web UI when plugin loading is available; iOS and Android wrappers: unavailable until their plugin loader supports it.
- Agents and hub: N/A: no new agent tool, prompt or skill; remote sessions execute on their owning daemon.
- Engine routes and hook events: use the existing session code route; no new hook event is required. Existing forwarding is in `packages/kollabor-engine/src/kollabor_engine/routes/code.py:227`.

## What people see
Placement: the Changes commit block has one overflow control containing **Amend Last Commit** and **Undo Last Commit**. Each opens its own confirmation dialog; the header has at most three visible controls at 240 px.

Amend confirmation: “Replace the last commit with the staged changes and this message?” Undo confirmation: “Move the branch back one commit and keep its changes staged?” Amend dialog buttons: **Amend Last Commit**, **Cancel**. Undo dialog buttons: **Undo Last Commit**, **Cancel**. Reuse the stash dialog focus trap: initial focus on Cancel, Escape cancels, and Cancel restores focus to the trigger. Preview says “Checked against remote branches as of the last fetch.” Loading: “Checking last commit…”. Empty: “No commit to change.” Error: “Could not change the last commit. Check the repository before retrying.” Published: “This commit may have been published. It cannot be changed here.” Stale: “The branch or index changed. Review the commit again.” Timeout: “Git timed out; the change may have happened. Refresh to check before retrying.” Lost response or cancellation: “Outcome unknown. Refresh to check before trying again.” Root or merge: “This commit cannot be changed here.” Detached: “Switch to a branch before changing this commit.” Shallow: “The parent commit is unavailable.” Dirty index on undo: “Unstage changes before undoing this commit.” Read-only: “This repository is read-only.” Outside workspace: “Open the repository root before changing this commit.” Fetch failure: “Could not confirm the commit is unpublished.”

## Contract
`last_commit_preview` is fetch-free and returns `{head, parent, branch, message, indexFingerprint, eligible, reason}`. Hash `git diff --cached --raw -z` in memory; reads never write objects. `amend_last` takes `{head, branch, indexFingerprint, message}`; `undo_last` takes `{head, branch, indexFingerprint}`. Derive and validate the parent on the daemon (`kollabor/code_service/git.py:215`). After the write gate, fetch every configured remote with a 60-second timeout per fetch; refuse if any fails or HEAD is contained in any remote-tracking ref. No remotes is allowed. The check cannot see unconfigured remotes. Pass each action budget through the engine and remote session hop (`kollabor/state/remote.py:123`); timeout returns `git_timeout` 504. The backend lane also owns `kollabor/state/remote.py` and `packages/kollabor-engine/src/kollabor_engine/routes/code.py` for that budget propagation.

Use the common-directory repository lock built by #1673. Check branch, HEAD and index fingerprint under that lock. Amend never lets Git move HEAD itself. Under the lock it runs the person's hooks with `git hook run pre-commit` and `git hook run commit-msg -- <message-file>` (300-second timeout each; bounded output in **Git Hook Output**; a failing hook stops the amend), writes the reviewed index with `git write-tree`, creates the commit with `git commit-tree <tree> -p <parent>` using the message file. Preserve the original author name, email and date from the amended commit. After hooks and right before `update-ref`, re-run the fetch of every configured remote, the containment check and the index fingerprint check under the lock; refuse if a fetch fails, HEAD is contained in a remote-tracking ref, or the fingerprint changed. Another person can still push between this fetch and `update-ref`. Then move HEAD with `git update-ref HEAD <new> <previewed-head>` so a moved HEAD is refused by Git. Then run `git hook run post-commit`. `git hook run` needs Git 2.36 or newer; older Git refuses with “Amend needs Git 2.36 or newer.” Verify the resulting parent equals the previewed parent; otherwise report “History changed during amend” with both commit IDs and do not retry. Undo requires the index equal HEAD and moves HEAD to the parent with `git update-ref HEAD <parent> <previewed-head>`; index and working tree stay unchanged, as in a soft reset. A moved HEAD must refuse. External writers can still race with index checks; the lock serializes only Kollab writers.

The repository lock is an OS file lock on `<git-common-dir>/kollab-write.lock` through `kollabor_config.file_lock.locked_file`. Every Git write and every editor save inside the repository takes it, across sessions and daemons. The plugin spec daemon lane builds it once.

The panel UI lives in the bundled Git plugin (`bundles/plugins/git/web/`, see `docs/specs/git-plugin.md`). The Git operations are new actions in the core daemon service `kollabor/code_service/git.py` (its `ACTIONS` table at `kollabor/code_service/git.py:407`), reached through the plugin's scoped session-code bridge from #1673; that spec keeps daemon Git in core and allows no engine-local Git process. Existing `/api/git` aliases session requests and carries the selected `codeRoot` (`packages/kollabor-webui/frontend/src/lib/code-fetch.ts:44`); daemon validates it and applies read-only gates (`kollabor/code_service/__init__.py:51`, `kollabor/code_service/__init__.py:109`). Register `last_commit_preview` in `GIT_READ_ACTIONS` in `kollabor/code_service/git.py` and add this spec’s writes to `ACTIONS` there; use POST for new actions and leave the engine GET allowlist unchanged; preserve literal path and workspace checks. The bridge allows exactly the names in `ACTIONS` and `GIT_READ_ACTIONS` in `kollabor/code_service/git.py`, plus the existing file-tree status read; it cannot call the file-write or terminal operations. Allowed Git mutations can write repository files. The bundled plugin is first-party code in the web page; this scope prevents mistakes, not malicious plugin code. Third-party sandboxing is out of scope. On `400 unknown_action` for a new action, hide that feature’s control and show “Restart this agent to use <Feature>.” Do not add a capability handshake. All proposed contracts are new, not existing APIs.

Render Git text and hook output as plain text, never HTML or Markdown; do not construct links from Git strings. Use one polite status region for loading and success and one alert region for failures. Reads use the existing 30-second timeout (`kollabor/code_service/git.py:29`). New actions raise `GitRequestError(status, code, message)` (`kollabor/code_service/git.py:46`). Reuse `unknown_action` 400, `read_only` and `git_read_only` 403, `path_outside_workspace` 403, `git_failed` 409 or 502 as appropriate, `git_output_too_large` 413 and `git_timeout` 504. New codes: `invalid_input` 400, `stale` 409, `unsupported` 422, `published` 409, `publication_unknown` 409 and `history_changed` 409. On timeout send SIGTERM to the Git process group, then SIGKILL after 2 seconds; never delete `.git/index.lock`. If a later write hits the lock, show “Git left a lock file. Remove .git/index.lock if no other Git command is running.” On timeout, cancellation, lost response, `git_output_too_large` 413 or `git_output_incomplete` 502 from a write, show “Outcome unknown. Refresh to check before trying again.” Refresh status and never retry automatically. Cancellation is client-side; daemon processes can continue until their timeout, including across a daemon restart. Git and hook output stays in this session’s panel, is never logged, and reaches a model only after confirmation in spec 20; do not promise redaction.

## Configuration
No new feature setting. The bundled plugin uses `plugins.git.enabled`, default true, saved globally through Settings > Plugins; #1673 must implement its packaged web lifecycle (`packages/kollabor-plugins/src/kollabor_plugins/settings.py:234`, `docs/specs/git-plugin.md:68`). Existing daemon `read_only`, `git.read_only`, and `git.allow_outside_workspace` policies apply (`kollabor/code_service/settings.py:28`, `kollabor/code_service/settings.py:46`). Bounds and confirmation behavior stay fixed in code for predictable behavior. Generated text is out of scope; any future generated text uses Settings > Providers > Profiles > Utility, resolved through `packages/kollabor-ai/src/kollabor_ai/jobs.py:82`, never a hardcoded model.

## Packaging
Bundled Git plugin, default on, disabled via Settings > Plugins, with its entry at today’s Git location: Owner, 2026-12-20. This feature depends on the plugin lifecycle, editor host and session-code bridge in #1673. See `docs/specs/git-plugin.md:72`. #1673 is a prerequisite. Shared daemon and editor facilities remain core; feature behavior belongs to the plugin.

## Security and privacy
Requests cross the authenticated web-to-engine-to-session-daemon boundary. Validate session ownership, selected folder and every path on the owning daemon. `call()` currently resolves the selected folder (`kollabor/code_service/__init__.py:109`); add the applicable outside-workspace policy check before using it. Apply existing read-only and outside-workspace gates; use argument arrays and never execute client-supplied shell. Git data may contain sensitive filenames, author names and source text; do not log payloads; only spec 20 may send Git output to a model after the person confirms. Relay traffic carries the existing session transport; do not assume its encryption or visibility properties without verifying that transport.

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
Step 0: mockup approved by the owner before any code.
1. #1673 must deliver: plugin lifecycle, editor host callbacks, session-code bridge and the Git panel move. Follow the build order in `docs/specs/git-plugin.md`: #3065, #1673, then features by priority; one lane at a time owns `git.py` and each starts from the merged previous lane. Wait for its contracts; no file scope is claimed here.
2. Backend lane owns `kollabor/code_service/__init__.py`, `kollabor/code_service/git.py` and `tests/unit/test_issue_<N>_amend_and_undo_commit.py`: implement the bounded operation and red-first service tests. Wait for lane 1.
3. UI lane owns `bundles/plugins/git/web/src/git-rewrite.tsx` and `packages/kollabor-webui/frontend/tests/amend-and-undo-commit-<N>.test.tsx`: implement controls, state, accessibility and red-first tests. Wait for lane 1; coordinate the contract with lane 2. These two lanes share no files.
4. Integration lane owns `bundles/plugins/git/web/src/index.tsx`, `bundles/plugins/git/kollab-plugin.json`, `docs/features/code-shell.md`, and `changes/<N>.added.md`: wire contributions and docs after lanes 2 and 3. The entry follows the shared plugin contract. Serialize shared backend and integration files across feature lanes; file the feature issue before work starts. Implementation handoff must include `bundles/skills/kollab-development/SKILL.md`.

## Test plan
Verify the mockup and screenshots at desktop, 820 px and 390 px through independent visual review. Write red-first tests in `tests/unit/test_issue_<N>_amend_and_undo_commit.py` and `packages/kollabor-webui/frontend/tests/amend-and-undo-commit-<N>.test.tsx`; cover amend message and staged tree, original author name, email and date, hook execution and output, changes during hooks and the final fetch and checks, parent mismatch with both IDs, soft undo, dirty index, refs, fetch failure, detached and merge, concurrent changes, policy. Run the changed Python test file 20 times for the required gate. Verify desktop at all three widths, keyboard and screen reader, local and remote daemons, disable/re-enable, workspace switching and existing Git flows. Live proof on desktop; on phone confirm plugin absence, then repeat full interaction only once phone plugin support exists. Include an XSS-subject fixture and verify plain-text rendering. An independent reviewer checks the exact final head; an independent visual reviewer checks screenshots at all three widths. Tmux spec: N/A: TUI is not touched.

## Measuring success
In a fixture repository, target 100% correct results across 20 repeated representative operations on desktop, with zero unintended file or index changes. Record results manually; no telemetry is collected (#421).

## Docs, site and changelog
- Repository: update `docs/features/code-shell.md`; README, `docs/reference/agent-guide/`, and CLAUDE.md only if their current contracts change.
- In app: update contextual help and Learn topic if one covers Git; What's New links to the changelog.
- kollabor.ai: update docs and screenshots when the feature ships; landing page and demo video are N/A unless they show this workflow.
- Add `changes/<N>.added.md`; only release work edits the consolidated changelog.

## Open questions
None.
