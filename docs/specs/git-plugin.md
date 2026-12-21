# feat(webui): move the Git panel into a bundled plugin

Issue: #1673  
Status: Draft  
Owner: Web UI  
Priority score: 2 | Blocks go-live: no

## Problem

Measured from code: Git navigation and its editor sidebar are built into the web UI, while plugin views are separate session views (`packages/kollabor-webui/frontend/src/components/shell/SessionPanel.tsx:84`, `packages/kollabor-webui/frontend/src/components/code/CodeEditorView.tsx:292`, `packages/kollabor-webui/frontend/src/plugins/surfaces.tsx:358`). Built-in plugin inventory currently has no web contribution (`packages/kollabor-plugins/src/kollabor_plugins/registry.py:1190`). People cannot turn just this panel off through the plugin switch. Frequency and user impact are not measured; daily use is an assumption. The existing request covers Git and Terminal (#1673); this spec covers Git first, with Terminal in a separate issue.

## Goal and non-goals

People find and use Git in its present place and can disable it in Settings > Plugins. The enabled panel retains current behavior, including remote workspaces and open editor state. Move the visible Git panel and its UI logic to a bundled plugin; extend the host only as needed. Keep the daemon Git service, shared Git helpers, file tree badges, editor, and policy enforcement in core. Do not add Git features, fix the separately filed bugs, migrate Terminal, or introduce generated text.

## Value and priority

| Factor | Scale | Score | Why |
|---|---|---|---|
| Value | 1 nice to have, 3 removes a real pain, 5 unlocks something people cannot do today | 3 | The panel can be disabled and plugin authors gain an editor-side host. |
| Reach | 1 rare or few people, 3 weekly, 5 every day for most people | 2 | Git panel use is unmeasured; recurring use is assumed. |
| Confidence | 1 a guess, 2 some evidence, 3 measured or asked for by people who use it | 3 | The owner asked for this directly on 2026-12-20 after using the panel. |
| Effort | 1 under a day, 2 a few days, 3 a week, 5 several weeks, 8 a month or more | 8 | Lifecycle, editor host, transport and parity work together run about a month. |
| Upkeep | 0 none, 1 some ongoing care, 2 needs regular attention or on-call | 1 | The host and bundled package need ongoing compatibility care. |

Priority score = 3 x 2 x 3 / (8 + 1) = 2. Go-live is not blocked: no evidence establishes a release dependency.

## User experience

1. With a folder selected, open Code, then Git in its existing session navigation position. The same resizable sidebar and shared editor appear (`packages/kollabor-webui/frontend/src/components/code/CodeEditorView.tsx:281`, `packages/kollabor-webui/frontend/src/App.tsx:483`).
2. View changes, stage or unstage files or all files, enter a commit message, commit or push; switch, create or delete branches; list, create or apply stashes; open the 20-entry log and a commit patch in an editor tab. Preserve existing prompts, errors, focus, data and action semantics.
3. Switch Code, Git and other views; the editor and panel state remain for the session. Switch the editor folder and all subsequent Git requests use that selected folder. Close a session, disable the plugin or reload to release its resources; preserve unsaved editor buffers.
4. In Settings > Plugins, turn Git off. Its entry and panel disappear immediately, any selected Git view falls back to Code, and file tree badges continue. Turn it on and the entry returns without a restart. Loading uses the existing spinner; unchanged empty and failure text is listed below. A package-load failure shows the new error below and does not break Code.

Desktop web request budget, excluding pre-existing shell/session and editor startup: on a cold enabled load, plugin inventory and asset requests precede mounting; measure the actual loader count, cache behavior and largest response in KiB in the implementation baseline rather than inventing a fixed count. Once mounted, initial Changes starts one status request and one branch-list request, independently; there are zero serial Git requests before the loading indicator (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:278`, `packages/kollabor-webui/frontend/src/components/code/git/branch-selector.tsx:228`). Status polls once per five seconds while active and idle; branch list refreshes while its menu is open; Stashes adds one list request initially and one per five seconds while visible, and Log adds one request on entry (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:304`, `packages/kollabor-webui/frontend/src/components/code/git/stash-selector.tsx:869`). Each action adds its existing request and any existing refresh. Preserve sequential, abortable polling; hidden or disabled panels make no Git polling requests. Largest response is unbounded by this spec because patch and status size depend on the repository; measure KiB for a named fixture before and after and report it, including plugin assets. The phone app does not load plugin code today (`packages/kollabor-webui/frontend/src/plugins/loader.ts:888`); there is no phone Git plugin request budget. PhoneLink browser behavior must be measured separately, not inferred from the native phone app.

Keyboard users can reach navigation, tabs, file actions and dialogs, operate them without a pointer, and recover focus on disable. Preserve existing screen-reader names, add an accessible name to the plugin host and announce loading/errors. Preserve touch usability at 390 px; new interactive controls target at least 44 x 44 CSS px without changing the existing panel's behavior.

## Surfaces

- Web UI: at 1280, 820 and 390 px preserve the current responsive editor/sidebar arrangement and plugin entry. Native phone does not load plugin code; provide the same explicit unavailable behavior as plugins-off, with no claim of phone parity. Verify the PhoneLink browser separately.
- TUI: N/A: no TUI commands, status widgets or modals change.
- CLI flags, slash commands and pipe mode: N/A: no new interface.
- Desktop app and iOS / Android wrappers: desktop web content receives the same plugin behavior if its loader is available; native phone plugin loading is out of scope. Verify each wrapper's actual loading path.
- Agents and hub: N/A: no tool, prompt, skill or new hub event. A remote session still runs Git on its session daemon, not on the browser or engine machine (`packages/kollabor-engine/src/kollabor_engine/routes/code.py:124`, `kollabor/code_service/__init__.py:109`).
- Engine routes and hook events: preserve the existing session Code routes and daemon dispatch; no new hook events. Existing plugin inventory and asset routes gain bundled package support.

## What people see

- Navigation and settings labels: `Code`, `Git`, `Settings`, `Plugins`. Existing panel controls include `Changes`, `Stashes`, `Log`, `Refresh`, `Stage All`, `Create Stash`, and `Apply Stash` (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:452`, `packages/kollabor-webui/frontend/src/components/code/git/stash-selector.tsx:280`). Preserve other existing labels and tooltips exactly.
- Existing loading: spinner for Git, `Loading…` for the branch list (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:430`, `packages/kollabor-webui/frontend/src/components/code/git/branch-selector.tsx:277`). Existing empty text: `No changes` and `No commits yet` (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:572`, `packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:190`).
- Existing failures include `Failed to read git status`, `Commit failed. Make sure files are staged.`, and `Push failed. Check the remote and your auth.`; daemon-provided error text and uncertain-push warning remain intact (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:288`, `packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:317`, `packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:360`).
- New host load failure: `Git could not be loaded. Check Settings > Plugins and try again.` Action: `Retry`. Disabled or plugins-off: no Git entry; if previously selected, show Code. No new empty-state text is needed.
- Existing issues #3065, #3076, #3077 and #3078 cover stash delete, branch identity, row layout and tooltips; #3066, #3067 and #3079 cover commit colors, unsaved indicator and tab save icon. Preserve their current behavior and do not re-spec their fixes.

## Contract

- Bundled package `bundles/plugins/git/kollab-plugin.json` declares stable ID `git`, web entry/assets and an editor-side panel identity. `bundles/plugins/git/web/src/index.tsx` binds that declaration. Extend built-in inventory, manifest validation, asset serving, loader and registry to resolve packaged assets and an optional engine factory for built-ins. Reuse enablement and live reconciliation (`packages/kollabor-plugins/src/kollabor_plugins/settings.py:234`, `packages/kollabor-webui/frontend/src/plugins/loader.ts:783`). Test installed and packaged builds. No engine factory is needed for Git initially.
- Add a declared editor-side contribution and host alongside existing plugin view APIs (`packages/kollabor-webui/frontend/src/plugins/sdk.ts:117`, `packages/kollabor-webui/frontend/src/plugins/registry.ts:25`). The host owns navigation, sidebar placement and retained mounts per session. Props include session ID, device identity, selected editor workspace, active/visible state and daemon notice; initial chat workspace alone is insufficient (`packages/kollabor-webui/frontend/src/components/code/CodeEditorView.tsx:137`, `packages/kollabor-webui/frontend/src/plugins/surfaces.tsx:364`). Selection and owner/epoch checks prevent old workspace results affecting a new one.
- Host operations provide open workspace file, editable working-copy versus base diff, and read-only virtual patch with loading, update and error handling. The host owns pane selection and editor state; the plugin does not access the global editor store (`packages/kollabor-webui/frontend/src/components/code/open-file.ts:110`, `packages/kollabor-webui/frontend/src/components/code/editor-store.ts:381`). Disabling a plugin cancels its work and removes its mount without discarding editor buffers.
- Provide a scoped session-code request capability using `codeFetch`, session identity, selected root, abort signal and existing response envelope. Preserve `/api/git` alias -> `/sessions/{id}/code/git` GET/POST, allowed actions, daemon notice, authentication, workspace validation and Git read-only/outside-workspace gates (`packages/kollabor-webui/frontend/src/lib/code-fetch.ts:25`, `packages/kollabor-engine/src/kollabor_engine/routes/code.py:227`, `kollabor/code_service/__init__.py:51`, `kollabor/code_service/settings.py:77`). Limit the capability to declared operations; `k.api` alone calls the plugin namespace and is not the session daemon (`packages/kollabor-webui/frontend/src/plugins/sdk.ts:205`). No engine-local Git execution or new local folder route.
- Core retains `kollabor/code_service/git.py` and its shared consumers in `kollabor/code_service/files.py` and `kollabor/code_service/folders.py`; core file tree `/api/fs/git-status` badges remain independent of plugin state (`kollabor/code_service/files.py:31`, `kollabor/code_service/folders.py:6`, `packages/kollabor-webui/frontend/src/components/code/file-tree.tsx:551`). No backend ownership migration is implied.
- Port current Git components, types and behavior into the bundled package and remove the hard-coded Git import/navigation only after host parity. Marcode has a Git sidebar composed from Git, branch and stash components (Marcode `apps/web/src/editor/git-panel.tsx:1`, Marcode `apps/web/src/editor/floating-code-pill.tsx:719`). Use it only to check visible interaction parity; its panel is also hard-coded, so do not port its mount, store coupling, VCS runtime or flat unstaged model (Marcode `apps/web/src/editor/git-panel.tsx:4`, Marcode `apps/web/src/editor/git-panel.tsx:63`).

## Configuration

`plugins.git.enabled` is global, defaults to `true`, and is changed in Settings > Plugins through the existing built-in settings path (`packages/kollabor-plugins/src/kollabor_plugins/registry.py:1181`, `packages/kollabor-plugins/src/kollabor_plugins/settings.py:257`). Reuse existing persistence and explicit choices; missing key means enabled. Existing code and Git safety settings remain authoritative. The five-second poll interval, panel placement and transport allowlist are fixed to preserve behavior and the trust boundary, not new settings. `?plugins=off` continues to suppress plugin code (`packages/kollabor-webui/frontend/src/plugins/loader.ts:888`).

## Packaging

Bundled Git plugin, enabled by default and placed at today's Git entry (Owner, 2026-12-20). It depends on the bundled web package lifecycle, editor-side panel slot, selected workspace and identity props, narrow editor operations, session-daemon transport, visibility and retained-view lifecycle gaps described in the Git plugin spec (`docs/specs/git-plugin.md`). No new push API or engine-local folder validator is needed for this migration. Core retains shared Git services; Terminal moves second in a separate issue.

## Security and privacy

The browser invokes authenticated session routes across the engine-to-daemon boundary. Enforce session ownership, operation allowlists, selected-root validation on the owning daemon, global and Git-specific read-only and outside-workspace policies exactly as today. Do not expose arbitrary daemon methods or editor store access. Git status, paths, diffs and commit messages travel to the session client; push may contact its configured remote and use existing Git credentials. Do not expose credentials in plugin assets, errors or logs. Existing relay transport may carry session traffic; do not claim contents are hidden from the relay without transport evidence. No generated text or provider request is added. For future generated commit, PR or branch text, use the Utility profile rather than a hard-coded model (Owner, 2026-12-20); `kollabor_ai.jobs.resolve` reads that job and falls back to Default when no Utility primary is selected (`packages/kollabor-ai/src/kollabor_ai/jobs.py:82`).

## Scenarios

- If Git is enabled and the selected editor workspace differs from the chat folder, then requests use the editor workspace; if they match, then they use that same folder.
- If Git is visible and idle, then status refreshes; if hidden or disabled, then its polling stops.
- If a remote session is selected and Git is invoked, then the remote daemon handles it; if local, then the local session daemon handles it under the same policy.
- If Git is disabled while selected and an editor buffer is dirty, then navigate to Code and retain the buffer; if enabled again, then restore the entry without losing the buffer.
- If a stale response arrives and the workspace or session has changed, then ignore it; if identity is still current, then apply the response.
- If plugins are suppressed or package loading fails, and the file tree is open, then its Git badges remain available; if Git loads successfully, then both remain independent.

## Failure modes

1. Missing or invalid package assets: show the specified load error and Retry; Code stays usable.
2. Disable during a request or mutation: abort client work, remove the mount, preserve buffers and do not claim a remote operation was undone; refresh on re-enable.
3. Remote daemon unavailable or outdated: retain its existing notice and retry behavior; never silently use local Git.
4. Read-only or outside-workspace denial: display the existing daemon error and perform no forbidden mutation.
5. Workspace or session changes during a response: discard stale data and never open a patch in the wrong editor.
6. Push response is lost: retain the existing uncertain-outcome warning and do not retry automatically.
7. Plugin registry update or mount throws: isolate the failure, fall back to Code, stop polling and allow Retry.
8. Invalid saved Git selection after disable or reload: select Code; retain editor state and do not recreate a hidden Git panel.

## Decisions

- Owner, 2026-12-20: ship Git as a default-on bundled plugin with its entry at the current location and a Settings > Plugins switch; this makes the panel optional without moving it for existing users.
- Owner, 2026-12-20: all future generated commit messages, PR text and branch names use the Utility profile, because provider choice belongs to Profiles; this migration generates nothing.
- Owner, 2026-12-20: Git moves first; Terminal is a separate later issue, so its transport and shortcut are outside this migration.
- Spec proposal: keep shared daemon Git operations and file-tree status in core for remote and non-panel consumers; move the visible panel first to preserve behavior.

## Build plan

Each lane owns only the listed files; serial dependencies prevent concurrent writes to shared files. Implementers first read `bundles/skills/kollab-development/SKILL.md`.

1. Lifecycle: own `packages/kollabor-plugins/src/kollabor_plugins/registry.py`, `packages/kollabor-plugins/src/kollabor_plugins/settings.py`, `packages/kollabor-engine/src/kollabor_engine/routes/plugins.py`, `packages/kollabor-webui/frontend/src/plugins/loader.ts`, `pyproject.toml`, `tests/unit/test_issue_<N>_git_plugin_lifecycle.py` and `packages/kollabor-webui/frontend/tests/git-plugin-loader-<N>.test.tsx`. Deliver built-in manifest/assets, enable/disable, failure and packaged-build handling. Waits on no lane.
2. Editor host: own `packages/kollabor-webui/frontend/src/plugins/sdk.ts`, `packages/kollabor-webui/frontend/src/plugins/plugin-declarations.ts`, `packages/kollabor-webui/frontend/src/plugins/registry.ts`, `packages/kollabor-webui/frontend/src/plugins/surfaces.tsx`, `packages/kollabor-webui/frontend/src/components/code/CodeEditorView.tsx`, `packages/kollabor-webui/frontend/src/components/code/open-file.ts`, `packages/kollabor-webui/frontend/src/components/code/editor-store.ts`, `packages/kollabor-webui/frontend/src/lib/code-fetch.ts`, and `packages/kollabor-webui/frontend/tests/git-plugin-host-<N>.test.tsx`. Deliver declared slot, retained lifecycle, props, editor callbacks and scoped transport. Waits on lane 1's inventory contract.
3. Panel migration: own `bundles/plugins/git/kollab-plugin.json`, `bundles/plugins/git/web/package.json`, `bundles/plugins/git/web/vite.config.mjs`, `bundles/plugins/git/web/src/index.tsx`, `bundles/plugins/git/web/src/git-panel.tsx`, `bundles/plugins/git/web/src/branch-selector.tsx`, `bundles/plugins/git/web/src/stash-selector.tsx`, `bundles/plugins/git/web/src/git-types.ts`, `packages/kollabor-webui/frontend/src/components/code/git/GitPanel.tsx`, `packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx`, `packages/kollabor-webui/frontend/src/components/code/git/branch-selector.tsx`, `packages/kollabor-webui/frontend/src/components/code/git/stash-selector.tsx`, `packages/kollabor-webui/frontend/src/components/code/git/git-types.ts`, `packages/kollabor-webui/frontend/src/components/shell/SessionPanel.tsx`, `packages/kollabor-webui/frontend/src/App.tsx`, and `packages/kollabor-webui/frontend/tests/git-plugin-parity-<N>.test.tsx`. Move UI, bind callbacks and remove hard-coded navigation; wait for lanes 1 and 2. Preserve unrelated changes and do not edit existing issue-specific tests.
4. Documentation and validation: own `docs/features/plugins.md`, `docs/reference/agent-guide/plugins-and-hooks.md`, `changes/<N>.changed.md`, and `tests/unit/test_issue_<N>_git_plugin_transport.py`. Document and verify lifecycle, remote policy and retained core consumers after lanes 1–3. If an additional source file is required, assign it explicitly before editing.

## Test plan

Write the lane-owned tests red first. Lifecycle tests cover built-in default, persisted disable/re-enable, packaged assets, broken asset isolation and plugins-off. Host tests cover manifest validation, focus, retained state, workspace/session fencing, cancellation, editor callbacks and fallback. Parity tests cover stage/unstage, commit, push, branch, stash, log/patch, view switching and both small and large widths. Transport tests cover local/remote daemon routing, session ownership, policy denial, stale responses and independent file tree badges/helpers; no internet. Run every new Python test file in required CI suites 20 times; one non-quarantined failure blocks the PR. Use injected clocks/events for polling tests. Tmux spec: N/A: this spec does not touch the TUI, per the task's test-scope instruction. Live proof: exercise enabled, disabled, reload, `?plugins=off`, selected workspace, remote daemon and unsaved editor buffers at 1280, 820 and 390 px; measure requests and response KiB. Test desktop wrapper, native phone's no-plugin state and PhoneLink browser on a phone, recording actual results. Sweep Code, file tree badges, existing plugin views and Terminal for regressions.

## Measuring success

On desktop web, pass 100% of the defined parity and lifecycle scenarios in the named fixture, with zero Git polls after hide/disable and zero lost unsaved buffers across view changes. Compare initial Git request counts and largest response KiB against the pre-migration fixture; record device, network log and before/after numbers. Record native phone and PhoneLink results separately; no usage-frequency baseline has been measured.

## Docs, site and changelog

- Repository docs: update `docs/features/plugins.md` and `docs/reference/agent-guide/plugins-and-hooks.md` with bundled web lifecycle, editor host and Git switch. Update README and `CLAUDE.md` only if their current statements become inaccurate.
- In the app: update existing Plugins help or Learn text only where it lists built-ins; no What's New entry unless the release process calls for one.
- kollabor.ai: N/A: no public UI or product claim changes; existing screenshots and demo need no change if parity holds.
- Add `changes/<N>.changed.md` for the plugin move and default-on switch; do not edit release changelogs directly.

## Open questions

- What are the measured cold-load inventory/asset request count and largest fixture response in KiB on desktop and PhoneLink? Capture before implementation and compare after; do not treat estimates as measurements.
