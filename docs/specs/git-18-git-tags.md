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
Open Tags, inspect tag names and target IDs, choose Create Tag, enter a name and commit ID, and confirm. Select Push Tag, choose a configured remote and confirm the tag name and remote. No push occurs on creation. Validate with Git; never force push.

The current panel polls status every five seconds while active (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:304`); status is scoped to the selected workspace (`kollabor/code_service/git.py:241`). The phone app does not load plugin code today (`packages/kollabor-webui/frontend/src/plugins/loader.ts:888`); it cannot use this feature until phone plugin hosting exists.
Desktop: 1 request to list tags, then 1 per page; create adds 1 mutation and 1 refresh; push adds 1 remotes request then 1 mutation. Cap each response at 256 KiB. Status continues polling every 5 seconds while visible; stash polling remains separate.
Keyboard: all actions, menus and dialogs are reachable and operable with Tab, Enter and Escape; restore focus on close. Provide descriptive accessible names and announce loading, errors and updates. Controls target at least 44 x 44 CSS pixels on touch.

## Surfaces
- Web UI: at 1280 and 820 px keep the existing editor sidebar; at 390 px stack or scroll without clipping. Phone over PhoneLink: unavailable until plugin code can load; do not present a nonfunctional action.
- TUI: N/A: no command, widget or modal changes.
- CLI, slash commands and pipe mode: N/A: unchanged.
- Desktop app and iOS / Android wrappers: desktop uses the web plugin; mobile wrappers inherit the phone plugin limitation.
- Agents and hub: N/A: no new agent tool, prompt, skill or hub message; a remote session uses its own daemon.
- Engine routes and hooks: use the authenticated session bridge; no new public hook event is required. Plugin lifecycle and stream events, if any, remain scoped to the plugin.

## What people see
Tab: “Tags”; loading: “Loading Tags…”; empty: “No tags.” Controls: “Create Tag”, “Tag Name”, “Commit”, “Push Tag”, “Remote”, “Confirm”, “Cancel”. Error: “Could not load tags.”; “Could not create tag.”; “Could not push tag.”

## Contract
Add `list_tags`, `create_tag`, `list_remotes`, `push_tag` daemon actions. List returns bounded `{name, target}` entries and pagination cursor; create takes validated tag name and full commit ID; push takes an existing local tag and configured remote identity, sends exactly `refs/tags/<name>:refs/tags/<name>` without force. Argument arrays and `--` where supported; reject option-like names and invalid refs. Honor read-only, remote session and workspace policy.

No tag-management feature was established in the inspected Marcode reference; no code is proposed for porting.

## Configuration
Reuse global `plugins.git.enabled`, default true, changed in Settings > Plugins; #1673 must implement and verify this built-in switch. Existing daemon policy settings remain authoritative (`kollabor/code_service/settings.py:77`). Limits and action semantics are fixed in code for predictable safety. N/A: no new project setting, environment variable or `/config` command.

## Packaging
Bundled Git plugin, enabled by default and disabled in Settings > Plugins, with its entry at today's Git position (Owner, 2026-12-20). Depends on PLUGIN-GAPS.md gaps 1 (bundled lifecycle), 2 (editor-hosted contribution), 3 (selected workspace and identity), 5 (the #1673 session-code bridge and remote transport), 7 (visibility) and 8 (retention); gap 4 (editor operations) applies where this feature opens or edits editor content. Gap 6 applies only if an engine-local folder route is added; do not validate remote paths on the engine. All new feature code belongs in the plugin; shared host capabilities belong in core.

## Security and privacy
Authorize the session and selected workspace at the daemon, preserve read-only and outside-workspace restrictions, and validate all untrusted paths and refs. The remote session runs Git on its own computer. No secrets are intentionally collected. Git push, if invoked, contacts the configured remote using existing credentials; a relay can see transport metadata and any content not protected by the existing transport. Do not log file contents, diffs or credentials.

## Scenarios
If a valid unique name and existing commit are confirmed, then create the local tag only. If the remote tag differs or the name already exists, then refuse without moving either tag. If a remote is selected and push is confirmed, then push only that tag.

## Failure modes
1. Duplicate name: “Tag already exists.”
2. Invalid name: “Enter a valid tag name.”
3. Missing commit: “Commit not found.”
4. Read-only: “Git is read only.”
5. No remote: “No remotes.”
6. Remote rejection: “Could not push tag.”
7. Disconnect after push: report unknown outcome and ask for manual verification, with no automatic retry.

## Decisions
- Owner, 2026-12-20: ship this feature in the default-on bundled Git plugin at the existing entry and allow disabling it in Settings > Plugins; this preserves placement and makes it optional.
- Owner, 2026-12-20: generated commit messages, PR text and branch names use the Utility profile in Settings > Providers > Profiles, never a hardcoded model. Profile resolution reads the configured Utility job and falls back to Default when no Utility use is set (`packages/kollabor-ai/src/kollabor_ai/jobs.py:82`). This feature generates none of those texts.

## Build plan
Paths below are proposed and must be reconciled with the final #1673 plugin layout before implementation; lanes own only the named files and wait where stated.
1. Plugin backend: `kollabor/code_service/git.py`, `kollabor/code_service/git.py`; waits for the #1673 session-code bridge and implements safe bounded operations.
2. Plugin UI: `bundles/plugins/git/web/src/tags.tsx`, `bundles/plugins/git/web/src/git-panel.tsx`; waits for lane 1 and adds list and confirmations.
4. Documentation: `docs/features/code-shell.md`, `changes/<N>.added.md`; waits for behavior and owns only these files. Read `bundles/skills/kollab-development/SKILL.md` before implementation.

## Test plan
Write red-first `tests/unit/test_issue_<N>_git_tags.py` for daemon behavior and `packages/kollabor-webui/frontend/tests/git-tags-<N>.test.tsx` for UI, access, errors and stale state. Add host/transport tests in separately named files if those contracts change. Run each new or changed Python test file in a required CI suite 20 times. Exercise real temporary Git repositories, two sessions and selected folders, disabled plugin, read-only and remote-daemon boundaries. Live proof on desktop at 1280, 820 and 390 px; phone proof is blocked until phone plugin loading exists. Sweep editor, Git panel, chat and remote session for regressions. N/A: tmux spec, because the TUI is not touched.

## Measuring success
In desktop fixture tests with a local bare remote, 100% of created tags point to the selected object and pushes affect only the selected ref.

## Docs, site and changelog
Update `docs/features/code-shell.md` and `docs/reference/agent-guide/components.md` if the host contract changes; add `changes/<N>.added.md`. Add concise in-app help for the new action. README, CLAUDE.md, Learn, What's New, site landing page, site docs, screenshots and demo video: N/A unless the implemented surface changes their existing claims.

## Open questions
None.
