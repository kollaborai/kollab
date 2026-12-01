# Development runtime state and credentials

Issue: #1447
Status: Implemented
Owner: Kollab runtime

## Problem
Source and nightly runtimes previously resolved state under the stable `.kollab` paths, reused the `kollab` keyring identity, and accepted ordinary provider credentials inherited from the launch shell. Running both channels could therefore read or write the same configuration and credentials.

## Goal and non-goals
Give source checkouts, nightly `.dev` binaries, and explicit dev launches a separate global and project state namespace, provider credential boundary, keyring identity, provider CLI home, cache roots, and service identity. Stable defaults remain unchanged.

This contract does not isolate OS account stores or third-party tools that ignore `HOME`.

## What people see
The dev channel stores global state below `~/.kollab-dev/.kollab/`, project-local state in `.kollab-dev/`, and provider CLI sessions below `~/.kollab-dev/`. Source and nightly runtimes select dev automatically. `KOLLAB_RUNTIME_CHANNEL=dev` selects it for one stable launch. Provider environment credentials require the `KOLLAB_DEV_` prefix.

## Contract
- `kollabor_config.config_utils` owns runtime channel detection, path resolution, private dev-home setup, and credential environment preparation.
- The CLI bootstrap chooses dev before application imports for source trees and `.dev` builds.
- Dev keyring entries use service name `kollab-dev`; stable entries retain `kollab`.
- Dev global paths, XDG paths, OAuth data, caches, and Hub state resolve under the isolated dev home. Unix Hub IPC uses `/tmp/kollabor-hub-dev`; stable runtimes retain `/tmp/kollabor-hub`.
- Dev project config paths use `.kollab-dev`; stable project paths remain `.kollab`.
- The dev runtime discards inherited provider credential variables, then imports explicitly prefixed `KOLLAB_DEV_*` provider credentials for the current process tree.

## Scenarios
- If a stable runtime and a dev runtime start in the same user home, then each sees distinct global and project configuration paths.
- If a stable runtime saves a provider key, then the dev runtime cannot resolve it from the stable environment, keyring service, or OAuth state.
- If a user supplies `KOLLAB_DEV_OPENAI_API_KEY`, then the dev runtime can use that key while the stable `OPENAI_API_KEY` is discarded.
- If a dev runtime cannot create or secure its private home, then startup fails instead of falling back to stable state.
- If a stable runtime starts without a channel override, then its existing paths and keyring identity remain unchanged.

## Failure modes
- An unsafe or unowned dev home: fail startup with a state initialization error.
- A stable provider credential without a dev-prefixed copy: provider resolution returns no key.
- An explicitly prefixed dev credential: make it available to the dev app and child processes after removing the prefix.
- A provider CLI that honors `HOME`: use its separate dev session directory.
- An external tool that ignores `HOME` or uses OS account-level auth: disclose that it remains outside this boundary.

## Decisions
- The runtime is selected automatically for source and `.dev` builds because those represent development code; stable installs retain their current behavior unless explicitly opted in.
- The private dev home is the process `HOME` so provider CLIs and XDG-aware tools inherit the same separation.
- Credentials must be explicitly dev-prefixed because inherited shell variables do not identify which channel owns them.
- The OS keyring cannot be physically separated on every platform, so the channel uses a distinct service identity.

## Test plan
- `tests/unit/test_issue_1447_dev_runtime_isolation.py` covers dev global/project paths, stable defaults, and the dev keyring identity.
- `tests/unit/test_issue_1447_dev_provider_credentials.py` covers rejection of ordinary inherited keys and acceptance of an explicit dev key.
- Concurrent isolation is checked by asserting stable and dev paths differ while stable defaults remain unchanged.

## Docs and changelog fragment
- `docs/configuration.md`, `docs/providers.md`, and `docs/reference/env-vars.md` document namespace and provider setup.
- `changes/1447.added.md` records the user-visible change.

## Open questions
None.
