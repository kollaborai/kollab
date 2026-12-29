---
title: "Release Process"
doc_type: release-process
created: 2026-05-04
modified: 2026-12-03
status: active
---
# Release Process

This checklist keeps Kollab releases repeatable, public-safe, and easy to
audit. It applies to the root `kollab` package and the workspace packages under
`packages/`.

## Release Owner

Each release should have one release owner. The owner is responsible for:

- confirming the release scope
- deciding the version
- running the validation gates
- checking the public repo surface
- tagging and publishing deliberately (releases are tagged whenever Marco
  decides, and agents may create a release tag ONLY when Marco explicitly
  instructs them to)
- recording follow-up issues for deferred work

## Versioning

Kollab uses SemVer-style versions:

- patch: bug fixes, documentation corrections, small compatibility improvements
- minor: new user-visible capabilities or meaningful workflow improvements
- major: breaking CLI, config, plugin, package, or API changes

Use a `vX.Y.Z` Git tag for public releases.

## Prepare a release in a writer worktree; tag merged main

Release preparation is source work and follows the normal isolated-writer PR
workflow in `SOFTWARE_DEVELOPMENT_LIFECYCLE.md`. Do not commit release files
on the integration checkout. The release build and tag use the exact merged
`main` commit after the designated integrator has synchronized the
integration checkout with `origin/main`.

1. Inspect the current repository/worktree status and latest release tag. Create
   a dedicated worktree and release branch from freshly fetched `origin/main`;
   confirm both path and branch are unused. Keep the integration checkout
   source-read-only.
2. Prepare the release in that worktree, using explicit paths for commits:
   - update the root version and every workspace package version to exactly
     `X.Y.Z`;
   - update all inter-package minimum-version constraints that are part of the
     same release;
   - update `uv.lock` using the supported lock command, then inspect the diff;
   - refresh the model directory from its external sources with
     `python scripts/update_model_directory.py && python scripts/validate_models.py`
     and include `bundles/data/models.json` in the release commit. The command
     is idempotent and reports "already matches the sources" when the directory
     is current; regeneration belongs to the release PR, never to a workflow
     that pushes on its own. This refresh captures the model directory as a
     release-preparation snapshot. During review, reviewers do not rerun `--check` against the live catalogs, because source values can change while the PR is under review. Reviewers inspect the committed registry diff and run `python scripts/validate_models.py` against the committed snapshot. This means that subsequent source drift is for the next release.
   - run `python scripts/changelog.py build`, which folds every entry file in
     `changes/` into `[Unreleased]` of both changelogs and deletes the files;
   - move intended entries from `[Unreleased]` into
     `## [X.Y.Z] - YYYY-MM-DD` in both changelogs, keeping them byte-identical;
   - add migration notes for breaking CLI, config, plugin, package, or API
     behavior;
   - keep internal debugging notes, generated indexes, credentials, raw
     transcripts, and speculative work out of release notes.
3. Review the exact release diff and commit only the release scope. Push the
   branch normally and open a DRAFT PR against `main`. A different AI agent
   must review the exact final head and record the required GitHub approval as
   whichever account, `kollaborai` or `maarco`, is not the PR author. Record
   reviewer identity and exact reviewed SHA in private maintainer audit
   evidence; keep the GitHub approval plain, with no AI attribution or footer.
   GitHub prohibits author self-approval. Required
   CI, resolved conversations, and current-base gates apply. When the
   code-owner gate is enabled, one of `@maarco` or `@kollaborai` must approve;
   when one account authored the PR, the other must approve. GitHub enforces
   the owner-account approval, not independent AI-review identity, which stays
   in private exact-head audit evidence.
   If the base advances, merge `origin/main` into the writer branch and push normally;
   never rebase or force-push.
4. The designated integrator merges the release PR only when it is within
   Marco's authorized release plan and all exact-head review, approval, CI,
   resolved-conversation, and current-base gates pass. Merge as `kollaborai`
   with a merge commit. Never use `--admin` or a ruleset bypass; stop if
   identity, bypass, or gate evidence is uncertain. In the integration
   checkout, run `git pull --ff-only origin main`, then verify its HEAD equals
   `origin/main` and identifies the release merge commit. If this fast-forward
   fails or the SHAs differ, stop and report the exact state; never reset,
   rebase, or force-push.
5. Only after the release gates below pass and Marco explicitly instructs the
   agent to tag, create the annotated `vX.Y.Z` tag on that exact merged-main
   commit and push that exact tag. Never tag the writer branch or push
   `--tags` broadly.
6. Once publishing is green, run `uv sync --all-extras` and
   `KOLLAB_VERSION=X.Y.Z bash install.sh` (the release binary in
   `~/.local/bin`). Do not build from uncommitted release changes or a scratch
   clone.

The integration checkout must match `origin/main` at the intended merge commit
before build or tag actions. Classify any other dirty path instead of removing
or carrying it into release scope. Verify the installed release's `kollab --version`
prints `Build: <branch> @ <8-character SHA>` immediately before the unchanged
final `kollab X.Y.Z` line. Report the source-checkout version separately if main
advances after the tag. Build identity comes from the
exact checkout used to build the artifact; detached checkouts report branch
`unknown` while retaining a resolvable short SHA, and each unavailable field
displays as `unknown`. Running agents keep the code they started with; list them
and ask before restarting any. These proofs are required in addition to the
existing package, artifact, tag, and publication gates below.

## Pre-Release Checklist

- [ ] `git status --short --branch` is reviewed.
- [ ] All machines used for this repo are checked for unpushed work.
- [ ] Release scope is summarized in `CHANGELOG.md` under the target version.
- [ ] `README.md`, `CONTRIBUTING.md`, `SUPPORT.md`, `SECURITY.md`, and docs links are current.
- [ ] No local runtime state, generated logs, raw transcripts, scratch files, or
      credentials are tracked.
- [ ] Secret and personal-data scans pass on the exact commit to be released.
- [ ] GitHub issue templates, PR template, and branch-protection settings match
      the current release gate.
- [ ] Package metadata versions match the release tag:
      `python scripts/check_version_parity.py` (engine, every workspace
      package, the web frontend bundle, and the desktop Tauri config must sit
      at one version; the publish workflow re-runs this against the tag and
      refuses to build or upload on drift).
- [ ] CLI starts locally.
- [ ] Engine starts locally when engine changes are included:
      `python -m kollabor_engine serve --port 7433`.
- [ ] Docker installed-user runtime smoke path passes when runtime/package
      behavior changed.
- [ ] The network end-to-end check passes on a real model when networking,
      the relay, joins or knocks changed:
      `OPENROUTER_API_KEY=... tests/docker/network_e2e/run.sh` (three Docker
      machines: one joins the first's network by code, they message each other,
      and the third knocks in from its own network; see
      `tests/docker/network_e2e/README.md`, #2142).
- [ ] tmux/raw-JSONL smoke evidence is captured for user-visible CLI/TUI/runtime
      behavior.
- [ ] The project's Mac runner (`kollab-ci-macos-arm64`) is online; every Apple Silicon release build
      needs it: `gh api repos/kollaborai/kollab/actions/runners --jq '.runners[]|{status,labels:[.labels[].name]}'`
      (needs an admin account).
- [ ] CI passes on the release commit.

## Recommended Local Commands

```bash
git status --short --branch
python scripts/check_version_parity.py
gitleaks detect --source . --no-git -v
gitleaks detect --source . -v
trufflehog git file://$PWD --only-verified
python -m py_compile kollabor/cli.py kollabor_cli_main.py plugins/hub/plugin.py
python -m pytest \
  tests/unit/test_hub_project_scope.py \
  tests/unit/test_provider_models.py \
  tests/unit/test_provider_security.py \
  tests/unit/test_gemini_provider.py
```

For Docker runtime validation:

```bash
scripts/docker-runtime.sh build
scripts/docker-runtime.sh smoke
```

## Mobile apps

`.github/workflows/mobile.yml` builds the iOS IPA on macOS and the Android AAB
on Linux. Pull requests that touch the phone app, Tauri project, or workflow run
unsigned compilation rehearsals. Rehearsal and release artifacts are retained
for three days. Android currently targets API 37 and uses NDK 29.0.14206865;
the job checks every bundled native library's ELF `PT_LOAD` alignment and fails
below 16 KB. A daily default-branch Android rehearsal warms the Gradle, cargo,
and npm caches without signing or uploading artifacts. Android builds retry up
to twice after a failure, including transient dependency download failures.
If iOS cannot acquire a hosted runner, the mobile retry workflow waits five
minutes and retries unstarted failed jobs, up to three attempts. It does not
retry started jobs or pull requests that have closed or changed head.

### GitHub Actions secrets

Add these as repository Actions secrets. The iOS build uses Tauri CLI 2.12.0's
manual-signing support, which imports the distribution certificate into a
temporary keychain and reads the provisioning profile from the environment.
The Android Gradle release variant reads the upload key from the runner's
temporary directory. Neither key is stored in the repository.

| Secret | How to create it |
| --- | --- |
| `IOS_DIST_CERTIFICATE` | In the Apple Developer account for team `7C5H84NP44`, create an Apple Distribution certificate. Export its certificate and private key from Keychain Access as a password-protected `.p12`, then store its base64 contents. |
| `IOS_DIST_CERTIFICATE_PASSWORD` | The password chosen when exporting that `.p12` file. |
| `IOS_APPSTORE_PROFILE` | Create an App Store Connect provisioning profile for bundle ID `ai.kollabor.kollab`, linked to the distribution certificate, download the `.mobileprovision`, and store its base64 contents. |
| `APPLE_API_KEY` | The key ID of an App Store Connect API key with the App Manager role. |
| `APPLE_API_ISSUER` | The issuer ID shown with that App Store Connect API key. |
| `APPLE_API_PRIVATE_KEY` | The contents of the downloaded API key `.p8` file. Apple only lets you download this private key once. |
| `ANDROID_UPLOAD_KEYSTORE` | Generate an upload key with `keytool -genkeypair -v -storetype JKS -keystore kollab-upload.jks -keyalg RSA -keysize 2048 -validity 10000 -alias kollab-upload`, register its certificate as the Play upload key, then store the JKS file's base64 contents. |
| `ANDROID_UPLOAD_KEYSTORE_PASSWORD` | The keystore password chosen by `keytool`. |
| `ANDROID_UPLOAD_KEY_ALIAS` | The alias passed to `keytool` (for the command above, `kollab-upload`). |
| `ANDROID_UPLOAD_KEY_PASSWORD` | The key password chosen by `keytool`. |
| `PLAY_SERVICE_ACCOUNT_JSON` | Create a Google Cloud service account, enable the Google Play Android Developer API, invite the service account in Play Console with permission to manage releases on testing tracks, and store its downloaded JSON key. |

Encode certificate, provisioning-profile, and keystore files without line
breaks. macOS uses `base64 -i file | tr -d '\n'`; Linux uses `base64 -w0 file`.
The API `.p8` and Play service-account JSON secrets are their raw file contents.

The Apple API secrets already used by desktop notarization are shared with the
iOS upload step. TestFlight upload requires all three Apple API secrets and all
three iOS distribution secrets. Play upload requires the four Android upload
secrets and `PLAY_SERVICE_ACCOUNT_JSON`. The pinned
`r0adkll/upload-google-play` action uses the Play Developer API edit flow to
place the signed AAB on the `internal` track; it does not publish to production.

### Rehearsal and release

A matching pull request runs the unsigned rehearsal automatically. To rehearse
a branch manually, dispatch the workflow with uploads disabled:

```bash
gh workflow run mobile.yml --ref <branch> -f upload=false
```

Pull requests always use unsigned builds and cannot upload to either store.
A manual dispatch signs builds when the signing secrets are configured. The
default `upload=false` only builds and stores the artifacts; setting it to
`true` enables uploads when all required upload secrets are also present.

The release controller calls the mobile workflow from the immutable release
tag source with uploads enabled. It runs beside the package and GitHub
release jobs and does not hold them: a failed phone build leaves the run red
without blocking the CLI release. After preparing and tagging a release as
described above, start it from reviewed `main`:

```bash
gh workflow run publish.yml --ref main -f tag=vX.Y.Z
```

With the iOS secrets configured, the workflow uploads the IPA to TestFlight
through `xcrun altool`. With the Android secrets configured, it uploads the AAB
to the Play internal track. The upload steps are skipped when their required
secrets are absent; build artifacts are still produced and are unsigned when
the platform's signing secrets are absent. The production track and App Store
submission remain a manual owner action after review.

Both platform build numbers are the seconds since 2026-01-01 UTC, taken when the
job starts, so a direct mobile run and a `publish.yml` run never reuse a number.
Each platform's store builds queue one at a time. iOS sets the number as
`CFBundleVersion` through Tauri's `bundle > iOS > bundleVersion` config, and
Android sets it as Gradle `versionCode`. iOS does not use Tauri's
`--build-number`: that appends the number to the app version, and App Store
Connect rejects a four-part `CFBundleVersion` such as `0.32.0.29921487`.
The iOS short version and Android `versionName` come from the release version
in `pyproject.toml`, checked with `scripts/check_version_parity.py`. Android
Gradle keeps its existing Tauri-property fallbacks for local builds that do not
set the CI environment variables. Before artifact upload, CI also reads the IPA
plist and verifies `CFBundleShortVersionString` against the release version.

## Publishing

1. Confirm the release commit is clean and scanned.
2. Create the annotated release tag on the synchronized merge commit
   (Prepare a release in a writer worktree; tag merged main, step 5).
3. Push that exact tag: `git push origin vX.Y.Z`, never `--tags`. Tags do not
   start publication. From reviewed `main`, dispatch the publishing controller:
   `gh workflow run publish.yml --ref main -f tag=vX.Y.Z`.
4. Let the publish workflow build and check the CLI binaries on all four
   existing platforms, unsigned Tauri desktop bundles for macOS arm64 and
   x86_64, and Linux x86_64 AppImage/Debian packages. Publish the packages, then
   create the GitHub Release with every asset attached. Before exposing the
   root `kollab` package, the workflow checks PyPI for the uploaded workspace
   packages for up to five minutes, allowing its package index time to catch up.
   The Binaries workflow compiles one isolated `frontend-dist` artifact. Every
   CLI producer passes that same output through `--frontend-dist`; desktop
   stages those binaries, and PyPI publication supplies the downloaded output
   through `KOLLAB_FRONTEND_DIST`. The `connection-service` workflow artifact
   packages the same frontend for the operator's service rollout. These two
   internal artifacts stay outside the 22-file public release manifest.
   Missing selected output or a failed frontend build stops packaging; old
   checkout output is never a successful build fallback.
5. Verify the package page, the four CLI binaries and their `.sha256` files,
   both architectures' `kollab-desktop-macos-*` `.app.zip`/`.dmg` pairs,
   both `kollab-desktop-linux-x86_64-X.Y.Z` packages, the Windows installer
   `kollab-desktop-windows-x86_64-X.Y.Z-setup.exe` and their checksums,
   and the install path after publication. `scripts/desktop_release.py` enforces
   the exact 22-file manifest and verifies every payload from the flattened
   artifact download directory. Checksums contain basenames, not build paths.
   The Binaries workflow builds and checks this set when the publishing
   controller calls it with the resolved release source SHA, or during a
   manual rehearsal; pull requests and branch pushes build no packages.
   The only PR-time binary build is the `ci/binary-smoke`
   CI job (one quick Linux smoke build, no artifacts, not a required merge
   check). Check the live publishing workflow state before dispatching; a
   manually disabled workflow does not execute. The controller's `head_sha`
   identifies reviewed workflow code on `main`, and its `source_sha` output
   identifies the tagged release source. These may differ when publishing an
   existing tag after a workflow repair. Every build checks out that immutable
   source SHA, while upload jobs check out the controller SHA. Record both
   SHAs, the annotated tag object, run ID/URL and artifact digests in private
   release evidence. Never move the tag to pick up publishing changes.
   A direct `binaries.yml` dispatch is a rehearsal and builds its selected
   workflow revision; it accepts no alternate source input. Use the publishing
   controller for an existing tag, without changing or creating refs.
   Each platform stages a hash/version-checked native CLI from
   the same workflow; absent version inputs use `pyproject.toml`, while a
   supplied tag must match it. macOS and Linux desktop asset names therefore
   use the same source version in every workflow context.
   A release builds the macOS apps with `apple_signing_mode: developer-id`:
   each `.app` is Developer ID signed, notarized and stapled, and so is each
   `.dmg` (#2602). The Apple repository secrets in
   `desktop/docs/apple-signing.md` must be set first; a missing or partial set
   fails the build before it starts. Nightly builds stay unsigned.
   Windows is built by the `desktop-windows` job for every publishing run: a
   native runtime, an NSIS installer and its `.sha256`, unsigned (SmartScreen:
   More info, then Run anyway; the release notes say so). The installer ships
   only if the job passes its agent check (`build_binary.py --agent-smoke`), and
   both the binary manifest job and the upload helper require the Windows
   installer in `desktop_release.verify_manifest(..., windows="required")`, so a
   release without the installer, or with half the pair, fails.
   macOS disk image creation retries up to three times with a short pause;
   a final failure stops the release and leaves the hdiutil error visible.
6. Re-run the secret scan on the exact public commit.
7. Install it locally (Prepare a release in a writer worktree; tag merged
   main, step 6) and verify the installed release version. Report the source
   checkout's version separately if main has since advanced.

### Publishing authority and activation

The workflow uploads all ten normal distributions with the existing GitHub
repository Actions secret `PYPI_API_TOKEN`: `kollab` and the nine packages in
`scripts/publish.py:PACKAGES`. `kollabor-voice` is not a separate normal
distribution; its code remains bundled with `kollab`. The pinned PyPA upload
action receives that secret only in its two upload steps, as user `__token__`
and password, and disables attestations because PyPI attestations require
Trusted Publishing. No browser sign-in or PyPI publisher setup is required.

`PYPI_API_TOKEN` is a repository secret, so its Actions availability is
repository-wide; the `pypi-publish` environment does not relocate or scope the
secret. The workflow references it only in the package-upload job, which is
protected by that environment. The job runs reviewed controller code from
`main`, without executing tagged build hooks. Keep the token out of validation,
source/build, binary, and GitHub Release jobs, command lines, logs, files,
artifacts, and outputs. Never print its value. Confirm that the secret exists
without reading or displaying it.

Create and read back the GitHub `pypi-publish` and `github-release`
environments. Each uses a custom deployment branch policy allowing only
`main`. No additional human reviewer is required. Preserve the protected-main
review/check gates and immutable `v*` tag rules. Do not remove the existing
`PYPI_API_TOKEN` secret or change repository secrets as part of release setup.

Build jobs have only `contents: read`, do not persist checkout credentials,
and receive no PyPI credential. Release build jobs disable automatic uv and npm
action caches; manual binary runs cannot select arbitrary source through a
dispatch input. The GitHub metadata lookup receives a step-scoped read-only
GitHub token. Only the GitHub Release job has `contents: write`. Repository
write access already permits GitHub release writes; default read-only workflow
permissions are a default, not a permission ceiling. The protected upload-job
environment and the secret references in that job constrain where this
workflow uses the PyPI token, but do not change the repository secret's scope.

After the reviewed workflow merge, enable with `gh workflow enable publish.yml`
if necessary, then dispatch from `main` with the existing tag. Verify the run's
resolved source matches the recorded release commit before accepting its
artifacts.

### Partial publication and Homebrew

The upload helper validates all twenty package archives before any PyPI
upload, checks existing remote digests, then stages only missing files.
Workspace publication is verified before uploading the root package. A
different digest stops the run; `skip-existing` is not a recovery policy.
GitHub assets are added only to a draft, checked against the exact 22-file
manifest, and verified remotely before the draft becomes public. Existing
assets with different bytes, unexpected names or an incomplete public release
are rejected; the publisher never clobbers them.

If a job fails after some writes, record the package/asset state and preserve
that run's artifacts. After diagnosis, rerun the failed upload job using those
same artifacts. A new full build can have different archive bytes and is not
an automatic retry. Do not delete packages, replace assets or retag to bypass
a mismatch.

The Homebrew tap already reconciles PyPI releases hourly in
`update-kollab-formula.yml`, including its own macOS installation/test gate.
No cross-repository dispatch token is needed in this publisher. After PyPI
verification, the release owner can request the existing manual path:
`gh workflow run update-kollab-formula.yml --repo kollaborai/homebrew-tap --ref main -f version=X.Y.Z`.
Check that run and the committed formula before reporting Homebrew complete.

For an optional local check of an existing Homebrew installation, run
`./scripts/homebrew_smoke_test.sh [EXPECTED_VERSION]` on macOS. This mode tests
the installed formula and isolates first-run user files in a temporary HOME;
it does not install or replace the formula. If it is absent, the script exits
with instructions. `--install` opts into installing an absent formula into the
selected Homebrew prefix. That prefix is not isolated by the temporary HOME,
so use `--install` only with a disposable Homebrew installation. The script
refuses to install over a formula that is already present. Failed runs clean up
the temporary HOME, cache, and config directories but leave the disposable
Homebrew prefix for inspection.

## Post-Release

- [ ] `main` matches current `origin/main`, `git status` lists none of the release's
      files, and the installed release binary reports X.Y.Z. The tag resolves to
      the recorded release merge; any later main SHA and source version are reported.
- [ ] Create follow-up issues for deferred work.
- [ ] The `README shots` workflow ran after `Publish release` finished. It captures the README
      screenshots from the released code with scripted agents (`scripts/readme_shots/`) and pushes a
      `docs/readme-shots-*` branch when an image changed. Look at every image, then open and merge
      that branch's PR, or delete the branch if the images are not good.
- [ ] Confirm installation instructions still work from a fresh environment.
- [ ] Confirm the changelog entry is visible and human-readable.
- [ ] Confirm support/security links point to public destinations.
