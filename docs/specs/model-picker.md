# Model picker

Issue: #1678  
Status: Implemented  
Owner: Web UI

## Problem
The current model is presented as a labeled form field in the session controls, and changing it opens a flat list that is harder to browse across configured providers.

## Goal and non-goals
Show the running provider profile, model and effort as one clickable row. Open a provider rail with the current selection active, searchable model choices, and favorite controls. Apply picks through the existing session model change path.

The original picker design does not alter the engine API, provider setup, approval controls, new-session behavior, or the main session creation flow. The discovery contract is described below.

## What people see
The right session panel shows one “Model” row with its model, effort and profile, plus the existing provider or harness icon. Clicking it opens the picker on the current profile. The picker contains Favorites and configured profile tabs, search across all profiles, model rows with effort and profile, and an optional favorite star. A gear at the bottom of the session picker rail opens Settings → Providers, closing the picker without changing the session. The profile list scrolls independently of the gear. Existing “Model” field usage in Session Options remains a field.

## Contract
`ModelPicker` continues to consume `EngineApi.listModelChoices(workspace)` and `profiles`, and calls its `onPick(ModelChoice)` callback. The running session callback continues through `applyModelChoice`, which uses `setSessionProfile` for native providers and the existing ACP model action for harnesses. Favorites are stored in browser local storage under `kollab.model-favorites.v1`.

Owning files: `packages/kollabor-webui/frontend/src/components/shell/ModelPicker.tsx` and its call site in `SessionPanel.tsx`. `AppSidebar.tsx` uses the same component for its existing Session Options model field and keeps that field contract.

## Scenarios
- If a user activates Add or manage providers, then Providers opens directly without changing the selected model, effort, session, or composer draft.
- If the session has a configured profile, model and effort, then the row displays that current selection and opens with that profile active.
- If the user searches a provider/model/effort phrase, then matching choices from configured profiles appear.
- If the user chooses a native provider model, then `applyModelChoice` requests the session profile change and the updated session is reported to the panel.
- If the user favorites a model, then the choice remains available in Favorites across picker openings.
- If the choices request fails, then the picker shows the existing load failure state and Retry action.

## Failure modes
- If the choices request fails initially, show the full-list load failure and Retry.
- If some provider options are unavailable, show the incomplete-provider notice and Retry.
- If choices are still being discovered, keep the discovery status visible while existing choices remain usable.
- If the user searches for no matching choices, show the no-match state.
- If there are no favorites, show the empty Favorites state.
- If local storage is unavailable or contains invalid data, start with an empty Favorites set.
- If applying a choice fails, preserve the existing error reporting and any engine read-back from `applyModelChoice`.

## Decisions
- The approved picker design is the model picker in `proto/mockups-1681` at `02c627a26`; its API-backed choice loading and session application behavior are retained.
- Main’s current engine choice loading, failed/busy states and session model application remain authoritative where the prototype branch changed unrelated surrounding UI.
- The AppSidebar Session Options field keeps its existing call-site props; `ModelPicker` preserves that default field mode.

## Test plan
- `tests/model-picker-1678.test.tsx`: verify the right panel row shows the running selection, opens the picker, and routes a selected API choice through the existing session change call.
- Run the frontend typecheck, test discovery check, Vitest suite, Node test suite, E2E runner, and production Vite build.

## Docs and changelog fragment
- `changes/1678.changed.md`
- This feature spec.

## Open questions
None.

## First-provider discovery refresh

After saving the first harness provider, request discovery refresh once. Later
polls observe its progress without repeatedly bypassing discovery backoff.

## Harness catalog discovery

A recognized Codex adapter with an equivalent explicit CLI context can read a
bounded, authenticated app-server catalog directly. The catalog retains each
model's own effort values. Unrecognized adapters, custom providers, managed
requirements, identity-affecting settings and unsupported native methods use
the ACP discovery path. A refusal is shown as unavailable. Other ACP harnesses
publish their advertised models before optional effort inspection completes. A
session still confirms changes through ACP.

The picker checks Codex home configuration and authentication-file metadata
before showing a warm result; it does not read authentication-file contents.
Keychain-only account changes and externally managed policy changes need an
additional invalidation signal and are not covered by this file check.

- Claude Code: advertised ACP options and an isolated probe; no equivalent SDK
  inventory shortcut has been qualified.
- OpenCode: advertised ACP options from a scratch-directory probe. Project paths
  use separate cache keys, but the probe does not read the actual project context;
  project-specific provider and model parity remains unverified.
- Antigravity CLI: advertised ACP options, including groups; model IDs are
  deduplicated and effort choices require a confirmed model switch. Live vendor
  qualification remains open.
- Local ACP Command: its configured command and arguments run in an isolated
  probe, using advertised options and confirmed model changes. The probe does
  not forward configured MCP servers; that does not prove a harness cannot
  independently start servers from its own configuration.
