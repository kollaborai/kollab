# feat(webui): list, create and push tags

Issue: parent #3068 (own issue filed after review)  
Status: Draft  
Owner: Web UI  
Priority score: 1.5 | Blocks go-live: no

## Problem
The panel has Changes, Stashes and Log (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:455`) but no tag management in its current Git action table (`kollabor/code_service/git.py:407`, `kollabor/code_service/git.py:758`). Usage frequency is not measured; assume occasional release work.

## Goal and non-goals
List local tags, create a lightweight tag at a selected commit and explicitly push one tag to a chosen configured remote. Non-goals: deleting, moving, signing or annotating tags; release creation.

## Value and priority
| Factor | Scale | Score | Why |
|---|---|---:|---|
| Value | 1–5 | 3 | Provides the stated workflow. |
| Reach | 1–5 | 2 | Estimated from the likely frequency; not measured. |
| Confidence | 1–3 | 1 | Based on code inspection, not user measurement. |
| Effort | 1, 2, 3, 5, 8 | 3 | Estimate includes plugin and host integration. |
| Upkeep | 0–2 | 1 | Git behavior and integration need ongoing care. |

Priority score = 3 x 2 x 1 / (3 + 1) = 1.5. No go-live blocker has been established.

## User experience
Open Tags from a fixed second tab row. Inspect tag names and target IDs, choose Create Tag, enter a name and commit ID, and confirm. Select Push Tag, choose a configured remote and confirm the tag name and remote. No push occurs on creation. Validate with Git; never force push.

The current panel polls status every five seconds while active and not busy (a mutation in flight) (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:304`); status is scoped to the selected workspace (`kollabor/code_service/git.py:241`). The phone app does not load plugin code today (`packages/kollabor-webui/frontend/src/plugins/loader.ts:888`); it cannot use this feature until phone plugin hosting exists.
Desktop: 1 request to list tags, then 1 per page; create adds 1 mutation and 1 refresh; push adds 1 remotes request then 1 mutation. Cap each response at 256 KiB. Status continues polling every 5 seconds while active and not busy (a mutation in flight); stash polling remains separate.
Keyboard: all actions, menus and dialogs are reachable and operable with Tab, Enter and Escape; restore focus on close. Provide descriptive accessible names and announce loading, errors and updates. All existing and new controls target at least 44 x 44 CSS pixels on touch. Per-row actions are always visible, real buttons with item-specific accessible names; keyboard users can open rows. The plugin move makes changed-file rows real buttons; place row actions beside, never inside, the row button. Dialogs use `role="dialog"`, `aria-modal` and `aria-labelledby`; initially focus Cancel, trap focus, and restore it to the invoking control if still mounted, otherwise the first item in its list, otherwise the section tab. Focus indicators have at least 3:1 contrast. Opening Git content closes the narrow overlay.

## Surfaces
- Web UI: at 1280 and 820 px keep the existing editor sidebar; below 640 px use the 280 px overlay and scroll inside it. Phone over PhoneLink: unavailable until plugin code can load; do not present a nonfunctional action.
- TUI: N/A: no command, widget or modal changes.
- CLI, slash commands and pipe mode: N/A: unchanged.
- Desktop app and iOS / Android wrappers: desktop uses the web plugin; mobile wrappers inherit the phone plugin limitation.
- Agents and hub: N/A: no new agent tool, prompt, skill or hub message; a remote session uses its own daemon.
- Engine routes and hooks: use the authenticated session bridge; no new public hook event is required. Plugin lifecycle and stream events, if any, remain scoped to the plugin.

## What people see
Recoverable read failures offer “Retry”. A disconnected daemon shows “Connection lost.”
Place “Tags” in a fixed second tab row; place Create Tag above the tag list and Push Tag on each tag row. Tab: “Tags”; loading: “Loading tags…”; empty: “No tags.” Controls: “Create Tag”, “Tag Name”, “Commit ID”, “Push Tag”, “Remote”, “Confirm”, “Cancel”. Push confirmation: “Push tag <name> to <remote>?” Error: “Could not load tags.”; “Could not create tag.”; “Could not push tag.”

## Contract
`list_tags {after: string | null}` → `{entries: [{name: string, target: full_oid}], next: string | null}`; `create_tag {name: string, commit: full_oid}` → `{ok: true}`; `list_remotes {}` → `{remotes: string[]}`; `push_tag {name: string, remote: string}` → `{ok: true}`. Successful actions return HTTP 200 in the existing `{success, data}` envelope; errors use the existing error envelope and the codes below. Use POST `/git`; leave `GET_GIT_ACTIONS` unchanged (`packages/kollabor-engine/src/kollabor_engine/routes/code.py:227`).

Add `list_tags`, `create_tag`, `list_remotes`, `push_tag` to `ACTIONS` as daemon actions. Every Git write and editor save in the repository takes the OS file lock on `<git-common-dir>/kollab-write.lock` through `kollabor_config.file_lock.locked_file`, across sessions and daemons. The plugin spec daemon lane builds this lock. List returns bounded `{name, target}` entries and pagination (100 entries per page, `after` request, `next` response, null at end; sort by full refname ascending; `after` is the last full refname returned, or null for the first page; reject a malformed or no-longer-existing cursor with 400 `invalid_cursor`); create validates the tag name with `_ref_name`, verifies the full target as a commit with `<oid>^{commit}`, and uses the resolved commit ID; push takes an existing local tag and configured remote identity, sends exactly `refs/tags/<name>:refs/tags/<name>` without force. Create uses `git tag` without `-f`; a duplicate must leave the original target unchanged. Return remote names only, validate names with `_ref_name` and membership, and full object IDs with `_commit_id` (`kollabor/code_service/git.py:215`, `:449`). Add `list_tags` and `list_remotes` to `GIT_READ_ACTIONS` (`kollabor/code_service/git.py`). Push uses a 60-second timeout and the daemon user’s Git credential helper or SSH agent; Kollab does not read, store or send credentials. Validate tag names with `_ref_name` for both create and push; use argument arrays and `--` before positional names, and reject option-like names and invalid refs. Honor read-only, remote session and workspace policy.

No tag-management feature was established in the inspected Marcode reference; no code is proposed for porting.

An older daemon returns 400 `unknown_action` (`kollabor/code_service/git.py:428`); hide the affected feature control and show “Restart this agent to use Tags.” Do not retry it. Each new action raises `GitRequestError(status, code, message)`; reuse `git_failed`, `unknown_action`, `read_only`, `git_read_only` and `path_outside_workspace` where applicable. Reads use the 30-second `GIT_TIMEOUT` (`kollabor/code_service/git.py:29`).

New error code: `invalid_cursor` (400). Reuse `unknown_remote` and `commit_not_found`.

## Configuration
Reuse global `plugins.git.enabled`, default true, changed in Settings > Plugins; #1673 must implement and verify this built-in switch. Existing daemon policy settings remain authoritative (`kollabor/code_service/settings.py:77`). Limits and action semantics are fixed in code for predictable safety. N/A: no new project setting, environment variable or `/config` command.

## Packaging
Bundled Git plugin, enabled by default and disabled in Settings > Plugins, with its entry at today's Git position (Owner, 2026-12-20). #1673 must deliver: bundled lifecycle, editor-hosted contribution, selected workspace and session identity, scoped session-code bridge with remote transport, visibility and retention; editor operations are required where content opens or changes. Do not validate remote paths on the engine. Panel UI belongs in `bundles/plugins/git/web/`, with entry `bundles/plugins/git/web/src/index.tsx`; Git actions belong in the core daemon `ACTIONS` table (`kollabor/code_service/git.py:407`). The scoped session-code bridge allows exactly the names in `ACTIONS` and `GIT_READ_ACTIONS` in `kollabor/code_service/git.py` for the `git` operation, plus the existing file-tree status read. It never permits direct file-write operations or terminal access. Feature actions are added only to those tables. Named Git actions may themselves write files. The first-party plugin runs in the page: this scope prevents mistakes, not malicious plugin code; third-party sandboxing is out of scope.

## Security and privacy
Authorize the session and selected workspace at the daemon, preserve read-only and outside-workspace restrictions, and validate all untrusted paths and refs. The remote session runs Git on its own computer. No secrets are intentionally collected. Git push, if invoked, contacts the configured remote using existing credentials; a relay can see transport metadata and any content not protected by the existing transport. Render Git-derived strings and content as text, never raw HTML. Git and hook output can contain secrets. Show it only in this session’s panel and never log request or response bodies, except that the confirmed review diff enters the chat transcript as described in spec 20. Do not promise redaction.

On timeout, stop the Git process with SIGTERM, then SIGKILL after 2 seconds. Never delete `.git/index.lock`. If a later write fails on that lock, show “Git left a lock file. Remove .git/index.lock if no other Git command is running.” Refresh after an uncertain write and never retry it automatically.

## Scenarios
If a valid unique name and existing commit are confirmed, then create the local tag only. If the remote tag differs or the name already exists, then refuse without moving either tag. If a remote is selected and push is confirmed, then push only that tag.

## Failure modes
1. Duplicate name: “Tag already exists.”
2. Invalid name: “Enter a valid tag name.”
3. Missing commit: “Commit not found.”
4. Read-only: show the daemon refusal unchanged.
5. No remote: “No remotes.”
6. Remote rejection: “Could not push tag.”
7. Disconnect or timeout after push: outcome is unknown; refresh and verify the remote before retry. Never retry automatically.

## Decisions
- Owner, 2026-12-20: ship this feature in the default-on bundled Git plugin at the existing entry and allow disabling it in Settings > Plugins; this preserves placement and makes it optional.
- Owner, 2026-12-20: generated commit messages, PR text and branch names use the Utility profile in Settings > Providers > Profiles, never a hardcoded model. Profile resolution reads the configured Utility job and falls back to Default when no Utility use is set (`packages/kollabor-ai/src/kollabor_ai/jobs.py:82`). This feature generates none of those texts.

## Build plan
Paths below are proposed and must be reconciled with the final #1673 plugin layout before implementation. Follow the build order and shared-file serialization in `docs/specs/git-plugin.md`; each lane owns only its named files. Step 0: mockup approved by the owner before any code.
1. Plugin backend: `kollabor/code_service/git.py`, `kollabor/code_service/__init__.py`; waits for the #1673 session-code bridge and implements safe bounded operations.
2. Plugin UI: `bundles/plugins/git/web/src/tags.tsx`, `bundles/plugins/git/web/src/git-panel.tsx`; waits for lane 1 and adds list and confirmations.
3. Documentation: `docs/features/code-shell.md`, `docs/reference/agent-guide/components.md`, `changes/<N>.added.md`; waits for behavior and owns only these files. Read `bundles/skills/kollab-development/SKILL.md` before implementation.

## Test plan
Provide a Retry button for recoverable read failures; never automatically retry an uncertain write. Test the restart message and focus restoration.
Write red-first `tests/unit/test_issue_<N>_git_tags.py` for daemon behavior and `packages/kollabor-webui/frontend/tests/git-tags-<N>.test.tsx` for UI, access, errors and stale state. Add host/transport tests in separately named files if those contracts change. Run each new or changed Python test file in a required CI suite 20 times. Test blob and tree targets are refused, option-like tag names are refused, pagination and stale cursors are deterministic, and duplicate create leaves the original target unchanged. Exercise real temporary Git repositories, two sessions and selected folders, disabled plugin, read-only and remote-daemon boundaries. Live proof on desktop at 1280, 820 and 390 px; phone proof is blocked until phone plugin loading exists. Sweep editor, Git panel, chat and remote session for regressions. Create and run a JSON tmux verification spec under `tests/tmux/specs/` (`CLAUDE.md:258`).

## Measuring success
In desktop fixture tests with a local bare remote, 100% of created tags point to the selected object and pushes affect only the selected ref.

## Docs, site and changelog
Update `docs/features/code-shell.md` and `docs/reference/agent-guide/components.md` if the host contract changes; add `changes/<N>.added.md`. Add concise in-app help for the new action. README, CLAUDE.md, Learn, What's New, site landing page, site docs, screenshots and demo video: N/A unless the implemented surface changes their existing claims.

## Open questions
None.
