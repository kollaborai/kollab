# feat(webui): move the Git panel into a bundled plugin

Issue: #1673  
Status: Draft  
Owner: Web UI  
Priority score: 2 | Blocks go-live: no

## Problem

Measured from code: Git navigation and its editor sidebar are built into the web UI, while plugin views are separate session views (`packages/kollabor-webui/frontend/src/components/shell/SessionPanel.tsx:84`, `packages/kollabor-webui/frontend/src/components/code/CodeEditorView.tsx:292`, `packages/kollabor-webui/frontend/src/plugins/surfaces.tsx:358`). Built-in plugin inventory currently has no web contribution (`packages/kollabor-plugins/src/kollabor_plugins/registry.py:1190`). People cannot turn just this panel off through the plugin switch. Frequency and user impact are not measured; daily use is an assumption. The existing request covers Git and Terminal (#1673); this spec covers Git first, with Terminal in a separate issue.

## Goal and non-goals

People find and use Git in its present place and can disable it in Settings > Plugins. The enabled panel retains current behavior, including remote workspaces and open editor tabs. Move the visible Git panel and its UI logic to a bundled plugin; extend the host only as needed. Keep the daemon Git service, shared Git helpers, file tree badges, editor, and policy enforcement in core. Do not add Git features, migrate Terminal, or introduce generated text. Fix keyboard, touch and visibility parity defects during the move.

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
3. Switch Code, Git and other views; the editor remains for the session. Retain panel state across view switches as new behavior: active tab, commit draft, log and error. Switch the editor folder and all subsequent Git requests use that selected folder. Hiding or disabling Git never closes editor tabs or discards unsaved buffers. A page reload retains only the existing unload warning; buffers are memory-only and are not restored (`packages/kollabor-webui/frontend/src/components/code/editor-store.ts:97`, `packages/kollabor-webui/frontend/src/components/code/CodeEditorView.tsx:206`).
4. In Settings > Plugins, turn Git off. Its entry and panel disappear immediately, any selected Git view falls back to Code, and file tree badges continue. Turn it on and the entry returns without a restart. Loading uses the existing MetaballLoader; unchanged empty and failure text is listed below. A package-load failure shows the existing plugin failure panel and does not break Code.

Desktop web request budget, excluding shell and editor startup: measure plugin inventory and asset requests and largest response in KiB on a named fixture before and after. The loading indicator appears before Git replies. Initial status completes before the branch selector mounts and requests its list: two serial Git requests (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:428`, `packages/kollabor-webui/frontend/src/components/code/git/branch-selector.tsx:108`). Status polls every 5 s; Stashes polls every 5 s on its tab; branch list refreshes every 10 s while its menu is open. Pause polls during mutations and whenever the panel is hidden or disabled; visibility gating fixes existing background polling. Log fetches on entry. Keep sequential abortable reads and the status revision guard against responses older than a mutation or stash refresh (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:279`). Git output is capped at 512 KiB per stream and status at 5,000 entries (`kollabor/code_service/git.py:29`); record actual response sizes including assets. Log is limited to 20 entries without a cursor; branch and stash lists are unpaged. Measure PhoneLink separately; native phone does not load plugin code.

Keyboard and touch parity fixes: file rows and per-row actions are always-rendered buttons, Tab reachable, with item-specific accessible names; Enter and Space open rows. Give tabs meaningful names, including the Changes count, and status letters text equivalents. Use a named Git panel region, a `role="status"` Loading Git announcement and `role="alert"` errors. On disable or fallback focus Code; failed Retry keeps focus on Retry. Controls have 44 x 44 CSS px touch targets, text contrast is at least 4.5:1 for normal text, and the sidebar closes after opening a file, diff or commit at 390 px.

## Surfaces

- Web UI: at 1280, 820 and 390 px preserve the current responsive editor/sidebar arrangement and plugin entry. Native phone does not load plugin code; silently omit the Git entry, as with plugins-off; do not claim phone parity. Verify the PhoneLink browser separately.
- TUI: N/A: no TUI commands, status widgets or modals change.
- CLI flags, slash commands and pipe mode: N/A: no new interface.
- Desktop app and iOS / Android wrappers: desktop web content receives the same plugin behavior if its loader is available; native phone plugin loading is out of scope. Verify each wrapper's actual loading path.
- Agents and hub: N/A: no tool, prompt, skill or new hub event. A remote session still runs Git on its session daemon, not on the browser or engine machine (`packages/kollabor-engine/src/kollabor_engine/routes/code.py:124`, `kollabor/code_service/__init__.py:109`).
- Engine routes and hook events: preserve the existing session Code routes and daemon dispatch; no new hook events. Existing plugin inventory and asset routes gain bundled package support.

## What people see

- Navigation and settings labels: `Code`, `Git`, `Settings`, `Plugins`. Existing panel controls include `Changes`, `Stashes`, `Log`, `Refresh`, `Stage All`, `Create Stash`, and `Apply Stash` (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:452`, `packages/kollabor-webui/frontend/src/components/code/git/stash-selector.tsx:280`). Use Title Case for button labels and tooltips, including `Stage All`.
- Existing loading uses an aria-hidden MetaballLoader; add `Loading Git` for screen readers. Empty states include `No changes` and `No commits yet` (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:190`). Log shows loading and an error with `Retry`, clears on workspace change, and never presents failure as empty.
- A returned push failure shows `Push failed. Check the remote and your auth.` A request error retains its message followed by `Check the remote before retrying; the push may have completed.` (`packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx:318`, `:365`).
- A package-load failure uses the existing `Git Failed to Load` PluginFailure panel and `Retry` (`packages/kollabor-webui/frontend/src/plugins/surfaces.tsx:181`). Disabled or plugins-off: no Git entry; select Code if needed. Initial status errors also offer `Retry`.
- Existing separate issues remain separate, except that this move fixes mouse-only rows and hover-only actions (D17).

## Contract

- Bundled package `bundles/plugins/git/kollab-plugin.json` declares stable ID `git`, web entry/assets and `contributes.editorPanels: [{"id": "git", "label": "Git"}]`. Validate a unique nonempty ID and label, and reject malformed or duplicate entries. `bundles/plugins/git/web/src/index.tsx` binds that declaration. Extend built-in inventory, manifest validation, asset serving, loader and registry to resolve packaged assets. Reuse enablement and live reconciliation (`packages/kollabor-plugins/src/kollabor_plugins/settings.py:234`, `packages/kollabor-webui/frontend/src/plugins/loader.ts:783`). Test installed and packaged builds. No engine factory is needed.
- Add a declared editor-side contribution and host alongside existing plugin view APIs (`packages/kollabor-webui/frontend/src/plugins/sdk.ts:117`, `packages/kollabor-webui/frontend/src/plugins/registry.ts:25`). The host owns navigation, sidebar placement and retained mounts per session. Props include session ID, device identity, selected editor workspace, active/visible state and daemon notice; initial chat workspace alone is insufficient (`packages/kollabor-webui/frontend/src/components/code/CodeEditorView.tsx:137`, `packages/kollabor-webui/frontend/src/plugins/surfaces.tsx:364`). Selection and owner/epoch checks prevent old workspace results affecting a new one.
- Host operations provide open workspace file, editable working-copy versus base diff, and read-only virtual patch with loading, update and error handling. The host owns pane selection and editor state; the plugin does not access the global editor store (`packages/kollabor-webui/frontend/src/components/code/open-file.ts:110`, `packages/kollabor-webui/frontend/src/components/code/editor-store.ts:381`). Disabling cancels reads and removes the mount without discarding editor buffers; writes are never aborted client-side.
- The first-party Git plugin runs in the web UI page; its bridge is a mistake-prevention API, not a sandbox against malicious plugin code. Third-party sandboxing is out of scope. Require explicit session ID and nonempty absolute selected root; never use global fallback. Pass `codeRoot` through the existing `/api/git` session route. The daemon resolves the real path and requires an existing directory; existing read-only and outside-workspace policies still apply (`kollabor/code_service/__init__.py:109`).
- The closed bridge permits only `git` and the existing file-tree status read. Git actions are POST through `/api/git`: reads `status`, `log`, `show`, `show_commit`, `diff`, `list_branches`, `current_branch`, `list_stashes`, `show_stash`; writes `stage`, `unstage`, `stage_all`, `unstage_all`, `commit`, `push`, `create_branch`, `switch_branch`, `delete_branch`, `create_stash`, `apply_stash`, `drop_stash` (`kollabor/code_service/git.py:407`, `:758`). `drop_stash` remains unavailable until #3065. No file writes or terminal operations through the bridge. Git operations belong in the daemon ACTIONS table; this migration adds no action. No engine-local Git process.
- Core retains `kollabor/code_service/git.py` and its shared consumers in `kollabor/code_service/files.py` and `kollabor/code_service/folders.py`; core file tree `/api/fs/git-status` badges remain independent of plugin state (`kollabor/code_service/files.py:31`, `kollabor/code_service/folders.py:6`, `packages/kollabor-webui/frontend/src/components/code/file-tree.tsx:551`). No backend ownership migration is implied.
- Port current Git components, types and behavior into the bundled package and remove the hard-coded Git import/navigation only after host parity. Marcode has a Git sidebar composed from Git, branch and stash components (Marcode `apps/web/src/editor/git-panel.tsx:5`, Marcode `apps/web/src/editor/floating-code-pill.tsx:719`). Use it only to check visible interaction parity; its panel is also hard-coded, so do not port its mount, store coupling, VCS runtime or flat unstaged model (Marcode `apps/web/src/editor/git-panel.tsx:4`, Marcode `apps/web/src/editor/git-panel.tsx:63`).

## Configuration

`plugins.git.enabled` is global, defaults to `true`, and is changed in Settings > Plugins through the existing built-in settings path (`packages/kollabor-plugins/src/kollabor_plugins/registry.py:1181`, `packages/kollabor-plugins/src/kollabor_plugins/settings.py:257`). Reuse existing persistence and explicit choices; missing key means enabled. Existing code and Git safety settings remain authoritative. The five-second poll interval, panel placement and bridge allowlist are fixed to preserve behavior and prevent accidental misuse, not new settings. `?plugins=off` continues to suppress plugin code (`packages/kollabor-webui/frontend/src/plugins/loader.ts:888`).

## Packaging

Bundled Git plugin, enabled by default and placed at today's Git entry (Owner, 2026-12-20). This move delivers the bundled web lifecycle, editor-side panel slot, selected workspace and identity props, editor operations, session-daemon transport, visibility and retained views described above. No new push API or engine-local folder validator is needed. Core retains shared Git services; Terminal moves second in a separate issue.

## Security and privacy

The browser invokes authenticated session routes across the engine-to-daemon boundary. Enforce session ownership, operation allowlists, selected-root validation on the owning daemon, global and Git-specific read-only and outside-workspace policies exactly as today. The bridge refuses file writes and terminal calls; the plugin does not access the editor store. Git status, paths, diffs and commit messages travel to the session client; push uses the daemon user’s Git credential helper or SSH agent; Kollab does not store, read or send Git credentials. Git and hook output can contain secrets. Show it only in this session's panel, never log it, and never send it to a model except through review after confirmation; do not promise redaction. Render Git-derived text as text, not markup. Existing relay transport may carry session traffic; do not claim contents are hidden from the relay without transport evidence. No generated text or provider request is added. For future generated commit, PR or branch text, use the Utility profile rather than a hard-coded model (Owner, 2026-12-20); `kollabor_ai.jobs.resolve` reads that job and falls back to Default when no Utility primary is selected (`packages/kollabor-ai/src/kollabor_ai/jobs.py:82`).

## Scenarios

- If Git is enabled and the selected editor workspace differs from the chat folder, then requests use the editor workspace; if they match, then they use that same folder.
- If Git is visible and idle, then status refreshes; if hidden or disabled, then its polling stops.
- If a remote session is selected and Git is invoked, then the remote daemon handles it; if local, then the local session daemon handles it under the same policy.
- If Git is disabled while selected and an editor buffer is dirty, then navigate to Code and retain the buffer; if enabled again, then restore the entry without losing the buffer.
- If a stale response arrives and the workspace or session has changed, then ignore it; if identity and status revision are still current, then apply the response.
- If plugins are suppressed or package loading fails, and the file tree is open, then its Git badges remain available; if Git loads successfully, then both remain independent.

## Failure modes

1. Invalid assets or a failed mount: show PluginFailure and Retry; Code stays usable.
2. Disable or daemon disconnect during a write: never auto-retry; report outcome unknown and refresh on reconnect or re-enable. Cancelling a read does not cancel a daemon write.
3. Daemon unavailable or outdated: show its notice and retry behavior; never silently use local Git.
4. Read-only or outside-workspace denial (403), or missing repository or item (404): show the error and do no forbidden mutation.
5. A stale workspace, session or status revision response is ignored.
6. Read timeout is 30 s, push is 60 s, and hook-running commits get 300 s with hook output kept and shown within the 512 KiB per-stream cap. On timeout, stop the Git process with SIGTERM, then SIGKILL after 2 s, and return `git_timeout` (504). A timeout, `git_output_incomplete` (502), or `git_output_too_large` (413) can leave a write outcome unknown: refresh and never automatically retry it. Never delete `.git/index.lock`; if a later write fails on it, show `Git left a lock file. Remove .git/index.lock if no other Git command is running.`
7. Output exceeds 512 KiB per stream or status exceeds 5,000 entries: show the daemon error; do not claim a write failed merely because its output was incomplete.
8. Push response is lost: show the uncertain-outcome warning and check the remote before retrying.
9. A selected plugin disappears: fall back to Code, retain open buffers, and stop polling.
10. A daemon answers `400 unknown_action` for a new action: hide that feature's control and show `Restart this agent to use <Feature>.` No capability handshake is needed (`kollabor/code_service/git.py:428`).

## Decisions

- Owner, 2026-12-20: ship Git as a default-on bundled plugin with its entry at the current location and a Settings > Plugins switch; this makes the panel optional without moving it for existing users.
- Owner, 2026-12-20: all future generated commit messages, PR text and branch names use the Utility profile, because provider choice belongs to Profiles; this migration generates nothing.
- Owner, 2026-12-20: Git moves first; Terminal is a separate later issue, so its transport and shortcut are outside this migration.
- Spec proposal: keep shared daemon Git operations and file-tree status in core for remote and non-panel consumers; move the visible panel first to preserve behavior.

## Build plan

Build #3065 panel fixes first, then this Git plugin move (#1673), then features in priority-score order. Only one lane at a time edits `kollabor/code_service/git.py`; each later lane starts from the merged previous one. The action lane also owns any required edits to `packages/kollabor-engine/src/kollabor_engine/routes/code.py` and `kollabor/code_service/__init__.py` read lists, serialized in the same order (`packages/kollabor-engine/src/kollabor_engine/routes/code.py:49`, `kollabor/code_service/__init__.py:31`). Each lane owns only its assigned scope; lane 4 also owns the tmux spec. Lane 3 owns the daemon changes and existing Git test and fixture import updates for this migration. Lane 2 and lane 3 hand off CodeEditorView serially. Implementers first read `bundles/skills/kollab-development/SKILL.md`.

1. Lifecycle: own `packages/kollabor-plugins/src/kollabor_plugins/registry.py`, `packages/kollabor-plugins/src/kollabor_plugins/settings.py`, `packages/kollabor-engine/src/kollabor_engine/routes/plugins.py`, `packages/kollabor-webui/frontend/src/plugins/loader.ts`, `pyproject.toml`, `tests/unit/test_issue_1673_git_plugin_lifecycle.py` and `packages/kollabor-webui/frontend/tests/git-plugin-loader-1673.test.tsx`. Deliver built-in manifest/assets, enable/disable, failure and packaged-build handling. Waits on no lane.
2. Editor host: own `packages/kollabor-webui/frontend/src/plugins/sdk.ts`, `packages/kollabor-webui/frontend/src/plugins/plugin-declarations.ts`, `packages/kollabor-webui/frontend/src/plugins/registry.ts`, `packages/kollabor-webui/frontend/src/plugins/surfaces.tsx`, `packages/kollabor-webui/frontend/src/components/code/CodeEditorView.tsx`, `packages/kollabor-webui/frontend/src/components/code/open-file.ts`, `packages/kollabor-webui/frontend/src/components/code/editor-store.ts`, `packages/kollabor-webui/frontend/src/lib/code-fetch.ts`, `packages/kollabor-webui/frontend/tests/git-plugin-host-1673.test.tsx`, and `packages/kollabor-webui/frontend/tests/git-plugin-transport-1673.test.tsx`. Deliver declared slot, retained lifecycle, props, editor callbacks and bridge; remove the hard-coded CodeEditorView mount after lane 3 is ready. Write bridge tests red first. Waits on lane 1's inventory contract.
3. Panel migration: own `kollabor/code_service/git.py`, `tests/unit/test_issue_1673_git_plugin_daemon.py`, `bundles/plugins/git/kollab-plugin.json`, `bundles/plugins/git/web/package.json`, `bundles/plugins/git/web/vite.config.mjs`, `bundles/plugins/git/web/src/index.tsx`, `bundles/plugins/git/web/src/git-panel.tsx`, `bundles/plugins/git/web/src/branch-selector.tsx`, `bundles/plugins/git/web/src/stash-selector.tsx`, `bundles/plugins/git/web/src/git-types.ts`, `packages/kollabor-webui/frontend/src/components/code/git/GitPanel.tsx`, `packages/kollabor-webui/frontend/src/components/code/git/git-panel.tsx`, `packages/kollabor-webui/frontend/src/components/code/git/branch-selector.tsx`, `packages/kollabor-webui/frontend/src/components/code/git/stash-selector.tsx`, `packages/kollabor-webui/frontend/src/components/code/git/git-types.ts`, `packages/kollabor-webui/frontend/src/components/shell/SessionPanel.tsx`, `packages/kollabor-webui/frontend/src/App.tsx`, and `packages/kollabor-webui/frontend/tests/git-plugin-parity-1673.test.tsx`. Move UI, bind callbacks, implement timeout termination and the longer commit timeout with captured hook output, and remove hard-coded navigation; wait for lanes 1 and 2. Update existing Git test and fixture imports in this lane; preserve their assertions and unrelated changes. Hand off mount removal to lane 2 after the port.
4. Documentation and validation: own `docs/features/plugins.md`, `docs/reference/agent-guide/plugins-and-hooks.md`, `changes/1673.changed.md`. Document and verify lifecycle, remote policy and retained core consumers after lanes 1–3. If an additional source file is required, assign it explicitly before editing.

## Test plan

Write the lane-owned tests red first. Lifecycle tests cover asset realpath containment including traversal and symlinks, built-in default, persisted disable/re-enable, packaged assets, broken asset isolation and plugins-off. Host tests cover manifest validation, focus, retained state, workspace/session fencing, cancellation, editor callbacks and fallback. Parity tests cover stage/unstage, commit, push, branch, stash, log/patch, view switching and both small and large widths. Transport tests cover local/remote daemon routing, session ownership, policy denial, explicit root, refused file-write and terminal calls, session-only output handling without logging or model transmission, plain-text Git rendering, stale responses and independent file tree badges/helpers; no internet. Run every new Python test file in required CI suites 20 times; one non-quarantined failure blocks the PR. Daemon tests cover SIGTERM then SIGKILL after 2 s, lock-file guidance, 300 s commits and captured hook output within the cap. Use injected clocks/events for polling tests. Create and run `tests/tmux/specs/git-plugin-1673.json` as required by `CLAUDE.md:258`, covering CLI startup and plugin lifecycle; web behavior needs browser proof. An independent reviewer checks screenshots at 1280, 820 and 390 px; hold if no independent reviewer is available. Live proof: exercise enabled, disabled, reload, `?plugins=off`, selected workspace, remote daemon and unsaved editor buffers at 1280, 820 and 390 px; measure requests and response KiB. Test desktop wrapper, native phone's no-plugin state and PhoneLink browser on a phone, recording actual results. Sweep Code, file tree badges, existing plugin views and Terminal for regressions.

## Measuring success

On desktop web, pass 100% of the defined parity and lifecycle scenarios in the named fixture, with zero Git polls after hide/disable and zero lost unsaved buffers across view changes. Compare initial Git request counts and largest response KiB against the pre-migration fixture; record device, network log and before/after numbers. Record native phone and PhoneLink results separately; no usage-frequency baseline has been measured.

## Docs, site and changelog

- Repository docs: update `docs/features/plugins.md` and `docs/reference/agent-guide/plugins-and-hooks.md` with bundled web lifecycle, editor host and Git switch. Update README and `CLAUDE.md` only if their current statements become inaccurate.
- In the app: update existing Plugins help or Learn text only where it lists built-ins; no What's New entry unless the release process calls for one.
- kollabor.ai: N/A: no public UI or product claim changes; existing screenshots and demo need no change if parity holds.
- Add `changes/1673.changed.md` for the plugin move and default-on switch; do not edit release changelogs directly.

## Open questions

- What are the measured cold-load inventory/asset request count and largest fixture response in KiB on desktop and PhoneLink? Capture before implementation and compare after; do not treat estimates as measurements.
