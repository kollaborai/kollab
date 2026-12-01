# Nightly desktop artifacts

Issue: #1446
Status: Implemented
Owner: Release engineering

## Problem

The nightly workflow publishes CLI binaries only. Desktop apps and packages are built for stable releases, and the macOS app updater reads only `/releases/latest`, so nightly desktop users cannot install or update a nightly app.

## Goal and non-goals

Build CLI and desktop artifacts from the same tested commit and nightly version, publish a complete checksummed release with commit provenance, and keep stable and nightly desktop update channels isolated. Preserve the existing stable release build and signing paths. PyPI publication remains stable-release-only.

## What people see

Stable macOS apps continue to offer stable releases. A nightly macOS app offers only complete nightly desktop releases and installs them from its update prompt. A draft or incomplete nightly release is not offered. A failed verification or app swap leaves the prior bundle installed.

## Contract

- `.github/workflows/nightly.yml` requires `ci/tests` success, calls `binaries.yml` with the selected source SHA and nightly version, and publishes a draft until the exact artifact manifest is present.
- `scripts/nightly_version.py` stamps Python and frontend metadata with `X.Y.(Z+1).devYYYYMMDDHHMM`, and Tauri metadata with the matching SemVer prerelease `X.Y.(Z+1)-dev.YYYYMMDDHHMM`.
- `scripts/desktop_release.py` names assets with the Python nightly version and verifies every payload against its SHA-256 sidecar.
- `nightly-provenance.json` records the nightly version, source commit, workflow run, and required test check. Its checksum is published beside it.
- The macOS updater identifies its channel from the installed app version. Stable apps query `/releases/latest`; nightly apps select the newest complete `nightly-*` entry from the release list. A nightly install checks the app zip checksum, provenance checksum, and GitHub tag target against the provenance source commit before staging.
- The existing same-volume bundle swap and signature validation remain the install boundary. Post-swap failure restores the previous app.

## Scenarios

- If the tested main commit has no complete nightly release, then CI builds all supported CLI and desktop artifacts from that SHA.
- If any package build or smoke check fails, then publication does not start.
- If upload stops partway through, then the release remains a draft and a retry replaces missing or partial assets before publishing.
- If a stable app checks for updates, then it queries only the stable endpoint.
- If a nightly app checks for updates, then it offers only a complete nightly release with its platform package and provenance pair.
- If an artifact checksum, provenance record, or tag target differs, then installation stops before replacing the app.
- If post-swap code-signature verification fails, then the prior app bundle is restored.

## Failure modes

1. `ci/tests` is missing or not successful: the workflow skips the build.
2. One platform package fails its build or smoke test: the release is not published.
3. An artifact or checksum is missing: exact manifest verification fails.
4. A release upload is interrupted: the release remains a draft and a rerun uploads with clobber.
5. A downloaded package is corrupted: SHA-256 validation prevents staging.
6. Provenance is malformed or names another version: validation prevents staging.
7. The nightly tag resolves to another commit: provenance validation prevents staging.
8. Bundle swap verification fails: the previous app is restored and the update reports failure.

## Decisions

- The installed app's package version selects its desktop channel. This makes the channel persistent across restarts and prevents stable apps from ever selecting a nightly.
- Tauri receives a SemVer-compatible `-dev.` prerelease form for the Python `.dev` version; the nightly timestamp and source version remain the same.
- Draft releases are the publication transaction boundary. Update clients cannot see them until the complete asset manifest and provenance pair are uploaded.
- The nightly workflow reuses the stable packaging jobs so platform package checks and macOS packaged tests run on their native runners.

## Test plan

- `tests/unit/test_issue_1446_nightly_desktop.py` checks Tauri version stamping and nightly release manifests.
- Rust updater tests cover nightly channel parsing, required provenance assets, version normalization, and failed-swap rollback; `binaries.yml` runs them on macOS.
- The reusable release workflow performs macOS package validation on macOS and Linux/Windows package smoke checks on their native runners.

## Docs and changelog fragment

- `docs/reference/agent-guide/releases.md`
- `docs/features/updates.md`
- `changes/1446.added.md`

## Open questions

None.
