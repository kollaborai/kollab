# feat(webui): generate pull request titles and bodies

Issue: parent #3068 (own issue filed after review)  
Status: Draft  
Owner: Web UI  
Priority score: 4.5 | Blocks go-live: no

## Problem
The existing panel uses the selected editor workspace and session (`packages/kollabor-webui/frontend/src/components/code/CodeEditorView.tsx:292`), with requests forwarded to the session daemon (`packages/kollabor-webui/frontend/src/lib/code-fetch.ts:44`, `packages/kollabor-engine/src/kollabor_engine/routes/code.py:124`). These are code observations, not usage measurements. Assumption: people working in Git repositories need this often; frequency has not been measured.
The current Git action table has status, log and commit display but no PR-text generation (`kollabor/code_service/git.py:407`).

## Goal and non-goals
Draft an editable PR title and body from the actual base-to-head changes. Do not create a PR or publish text.

## Value and priority
| Factor | Scale | Score | Why |
|---|---|---|---|
| Value | 1–5 | 3 | Reduces PR writing effort. |
| Reach | 1–5 | 3 | Assumed weekly use. |
| Confidence | 1–3 | 2 | Existing branch data supports this; usage is unmeasured. |
| Effort | 1, 2, 3, 5, 8 | 3 | Needs bounded comparison and provider integration. |
| Upkeep | 0–2 | 1 | Prompts and provider behavior need care. |

Priority score = 3 x 3 x 2 / (3 + 1) = 4.5. Estimates are assumptions.

## User experience
In the PR form from spec 05, choose base and head, then Generate PR Text. Review and edit the title and body before creation. If either field contains text, confirm replacement. If the comparison changes during generation, discard the result.

Desktop web request budget and target response size, not measured: Opening the form: one comparison metadata request after the panel status request; target response 64 KiB. Generation: one request, one response at most 16 KiB. No generation polling; existing 5-second status polling stops hidden (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:304`). Phone app does not load plugin code today; phone request budget is zero until support exists. All controls are keyboard operable, have matching screen reader names, announce progress/errors without stealing focus, and use at least 44 x 44 CSS pixel touch targets at phone width.

## Surfaces
- Web UI: at 1280 and 820 px retain the editor sidebar; at 390 px use its narrow layout without horizontal clipping. Phone over PhoneLink: unavailable until plugin loading is implemented; then use the same accessible narrow layout.
- TUI: N/A: no terminal surface changes.
- CLI flags, slash commands and pipe mode: N/A: no changes.
- Desktop app and iOS / Android wrappers: desktop web surface follows the same plugin behavior; phone wrappers remain blocked on plugin loading.
- Agents and hub: no new tool, prompt, skill or hub operation; a remote session runs on its selected daemon.
- Engine routes and hook events: use the authenticated session bridge; no new hook event is specified. Existing plugin event streams must not be confused with Git hooks.

## What people see
Button: “Generate PR Text”. Fields: “PR Title”, “PR Body”. Confirmation: “Replace PR text?”, “Replace Text”, “Cancel”. Loading: “Generating PR Text…”. Empty: “No changes between base and head.” Error: “Could not generate PR text.”

## Contract
Plugin `generate_pr_text` accepts validated base/head identities, obtains a bounded comparison on the selected daemon and returns `{title, body, baseOid, headOid}`. Reject a comparison that exceeds the cap, is outside policy, or changes before application. Resolve `utility` using `kollabor_ai.jobs.resolve` (`packages/kollabor-ai/src/kollabor_ai/jobs.py:82`), preserving existing fallback behavior. No automatic publish.

Reference implementation: Marcode calls `generatePrContent` in `apps/server/src/git/GitManager.ts:3144`, with provider operation in `packages/provider-core/src/server/textGenerationOperations.ts:118`. Port base/head comparison and structured title/body generation; drop provider-specific models and thread state.

## Configuration
No new feature setting. The existing global plugin enabled switch controls availability; the owner requires its default to be on. Read-only and outside-workspace policy remain existing agent settings (`kollabor/code_service/settings.py:20`, `kollabor/code_service/settings.py:77`). Timeouts, output caps and safe Git flags are fixed code limits to keep behavior predictable. Settings > Plugins controls the plugin.

## Packaging
Bundled Git plugin, on by default, with its entry in the current Git location and a switch in Settings > Plugins (Owner, 2026-12-20; #1673). Prerequisites from the Git plugin spec (`docs/specs/git-plugin.md`): bundled web package lifecycle (gap 1), editor-hosted contribution (2), selected workspace/session/visibility (3), session-daemon transport (5), visibility-aware refresh (7), and retained lifecycle (8). Preserve editor callbacks (4) for existing panel parity; validate folders at their owning daemon boundary (6). The phone app does not load plugin code today (`packages/kollabor-webui/frontend/src/plugins/loader.ts:888`); phone access is blocked until that separate capability exists.

## Security and privacy
Use the selected session's daemon and existing workspace validation, read-only and outside-workspace gates (`kollabor/code_service/__init__.py:51`, `kollabor/code_service/settings.py:77`). Authenticate every request; never accept a shell command or arbitrary remote URL from the browser. Do not log credentials, diffs, generated text, hook output, or provider tokens. Transport only the necessary data; the relay can observe routing and encrypted traffic metadata, and plaintext only if its actual transport terminates encryption; verify the deployed transport before claiming stronger privacy.

Generation sends bounded repository content to the configured Utility provider only after the person requests it; PR submission sends reviewed text and branch metadata to the selected host. Git hooks may expose local output, so treat it as sensitive and render it as text.

## Scenarios
- If base and head differ and generation succeeds, then populate both fields; if there are no changes, then show the empty state.
- If either field contains text and replacement is cancelled, then preserve both; if confirmed, then replace both.
- If either ref changes while generating, then discard the result; if stable, then allow edits.

## Failure modes
1. Missing base: request a base.
2. Empty comparison: do not call provider.
3. Oversized diff: refuse and explain.
4. Provider unavailable: retain fields.
5. Invalid or empty title: reject result.
6. Ref changes: discard result.
7. Workspace boundary denial: do not send content.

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
- Feature web file: `bundles/plugins/git/web/src/pr-generation.tsx`. Generation and PR features share contracts; spec 03 waits for specs 02, 04 and 05, and spec 04 integrates with the form in 05. Implement the host bridge on the selected daemon; no engine-local Git shortcut.

## Test plan
Red-first: `tests/unit/test_issue_<N>_pr_generation.py` and `packages/kollabor-webui/frontend/tests/pr-generation-<N>.test.tsx`. Cover each scenario and failure above with deterministic fixtures.

Start with failing tests; use fake providers, local Git repositories and fake host responses, never the internet. Run every new or changed Python file in a required CI suite 20 times; any non-quarantined failure blocks the PR. Verify read-only and outside-workspace rules, selected remote session, hidden/disabled state, stale responses, keyboard and screen reader labels. Live proof: desktop web at 1280, 820 and 390 px; after phone plugin loading ships, repeat on a phone over PhoneLink. Sweep existing stage, commit, push, branch, log and stash behavior. Tmux spec: N/A: TUI is not touched.

## Measuring success
Kollab has no usage telemetry yet (#421), so success is measured on fixtures, not counted in the field. With a fake Utility provider, 20 runs on fixture branches: title and body are generated from the base-to-head range, never published without the person pressing Create PR, and a head that moves between generate and use returns the stale error. Target 20 of 20. One live run on the real Utility profile before release.

## Docs, site and changelog
Update `docs/features/code-shell.md` with behavior and limits, and its `docs/reference/agent-guide/components.md` entry if the contract changes. Update in-app Learn/help and What's New if they describe Git. README, CLAUDE.md, landing page, site docs, screenshots and demo video: review for affected claims; update only if affected. Add `changes/<N>.added.md`; do not edit the release changelog.

## Open questions
None.
