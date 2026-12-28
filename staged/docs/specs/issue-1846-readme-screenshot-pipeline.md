# README Screenshots and Release Demo Capture

Issue: #1846
Status: Implemented
Owner: Release automation

## Problem

The README screenshots need a repeatable refresh path tied to published
releases. The website demo video can still show an older UI, so one capture run
must also produce current demo media tied to the source release. Captures must
be reproducible and reviewable before generated images are proposed for the
repository. The stale video is reported in PR #2490; no frequency measurement
is available.

## Goal and non-goals

Provide a login-free capture workflow that runs after a successful release
publish, can also run manually from a selected ref, and produces eight stills,
a scripted demo recording, and its poster. Image changes are proposed on a
separate branch for review; the video is uploaded as a capture artifact for
site-side validation.

This feature does not redesign the screenshots, fix WebUI rendering blemishes,
publish the video to the website, merge generated image changes automatically,
or write generated images directly to `main`.

## What people see

- A successful `Publish release` run starts a capture on the newest stable
  release tag.
- A maintainer can dispatch a capture from a branch or tag. The `propose` input
  controls whether changed images are proposed.
- A pull request that changes the capture scripts or workflow runs capture as a
  self-test and does not propose image changes.
- A successful capture produces five README views and a manifest. A proposal
  pushes a `docs/readme-shots-*` branch and opens a draft pull request when the
  repository permits Actions to create pull requests.
- The capture artifact also contains eight stills: the five existing views and
  Code, Git, and Terminal workspace views with expanded session controls. It
  contains `app-demo.mp4`, `app-demo.webm`, and `app-demo-poster.webp` from the
  scripted product session.
- The demo shows the prompt entered in the coordinator composer. Agents and the
  model are scripted stand-ins, startup notices are hidden, and the terminal
  prompt is generic. Detected transient raw tool-markup intervals are removed
  from the recording.
- The manifest records the source commit and each video asset's byte size and
  SHA-256 hash so site-side validation can identify the exact captured assets.
- If the generated images match the current `docs/media` images, the proposal
  job reports that there is nothing to propose.

## Contract

- Workflow: `.github/workflows/readme-shots.yml`.
- Release trigger: on completion of `Publish release`; only a successful run
  dispatches capture. The dispatch selects the newest release that is neither a
  draft nor a prerelease and starts the capture on that tag.
- Manual trigger: `workflow_dispatch` captures the ref used to start the run;
  `propose` defaults to true.
- Pull request trigger: changes under `scripts/readme_shots/` or to the
  workflow run capture only.
- The capture job runs on `macos-15`, Python 3.14, and Node 24. It installs the
  workspace and frontend dependencies, installs FFmpeg and Tesseract, then runs
  `scripts/readme_shots/run.py --out <directory>`.
- The runner builds the frontend in an isolated work directory and starts a
  local scripted model, engine, WebUI, and four demo agents. It requires no
  login, API key, or network model service. `--work` accepts an empty directory;
  `--keep` retains scratch state for diagnosis.
- The capture checks page text and output bytes for private strings, including
  runtime-derived paths and identity values. `README_SHOTS_DENY` can add a
  denial pattern. Chromium arguments can be replaced with
  `README_SHOTS_CHROMIUM_ARGS`.
- The eight stills are `hero-dark`, `shot-acp-dark`, `shot-apps-dark`,
  `shot-mobile-dark`, `shot-roster-dark`, `shot-code-dark`, `shot-git-dark`,
  and `shot-terminal-dark`. Outputs include these views as WebP when a
  supported converter is available, their full-resolution PNG sources under
  `png/`, and `manifest.json` with filenames, dimensions, sizes, Kollab version,
  and source commit. If neither Pillow nor `cwebp` is available, PNGs are
  retained and listed in the manifest.
- The runner records the scripted session at 1280 by 800 pixels, removes
  detected raw tool-markup intervals, and encodes `app-demo.webm` (VP9),
  `app-demo.mp4` (H.264), and `app-demo-poster.webp`. The manifest's `video`
  entries contain each asset's filename, byte size, and SHA-256 hash. The
  workflow uploads the complete output as the `readme-shots` artifact for 30
  days; publishing the video to the site remains a downstream step.
- The proposal job copies the five WebP images into `docs/media/`, compares
  them with the checked-in images, and pushes changes on a separate branch. It
  never pushes generated images directly to `main`. If Actions cannot create a
  pull request, the branch remains pushed and the run summary gives a link for
  opening one manually.

## Scenarios

- If `Publish release` succeeds and a stable release exists, then capture runs
  from the newest stable tag and the proposal job compares its images with
  `docs/media/`.
- If `Publish release` fails, then the release capture dispatch does not run.
- If a maintainer dispatches the workflow with `propose` false, then the chosen
  ref is captured without pushing an image branch.
- If a pull request changes a capture script or this workflow, then capture
  runs as a self-test and no proposal job runs.
- If generated WebP files differ from the checked-in images and proposing is
  enabled, then the workflow pushes a separate branch and attempts to open a
  draft pull request.
- If capture succeeds, then the workflow artifact contains all eight stills,
  the MP4 and WebM recordings, the WebP poster, and manifest hashes for the
  video files.
- If the recording contains detected raw tool markup, then those intervals are
  cut from the encoded video before the artifact is uploaded.
- If the generated images are unchanged, then the workflow succeeds without
  pushing a branch.

## Failure modes

- If no stable release tag exists after a successful publish, the dispatch job
  exits with an error instead of selecting a draft or prerelease.
- If the selected ref predates `scripts/readme_shots/run.py`, capture fails with
  an error identifying the missing runner.
- If building the frontend, starting the scripted stack, or capturing a view
  fails, the capture job fails; the job also has a 30-minute timeout.
- If page text or output bytes match a privacy denial rule, the runner rejects
  the capture and exits unsuccessfully.
- If FFmpeg or either required codec cannot encode the recording, or Tesseract
  cannot scan sampled frames, or Pillow cannot read or convert them for OCR and
  poster generation, then capture fails before reporting a complete artifact.
- If image conversion is unavailable locally, capture keeps PNG deliverables
  and records their filenames in the manifest. The workflow proposal requires
  all five WebP files and fails if one is missing.
- If a required image is missing during proposal, the job reports the missing
  file and does not open a pull request.
- If the repository setting prevents Actions from opening pull requests, the
  image branch is still pushed and the workflow summary provides a manual
  compare link.

## Decisions

- PR #1846 uses `workflow_run` followed by a dispatch on the release tag because
  the publishing workflow creates releases with its workflow token and a plain
  release-published event does not start another workflow.
- Capture runs on `macos-15` so the WebGL agent gems render with GPU support;
  the Linux fallback renders them flat.
- The demo uses scripted local agents and model responses so capture needs no
  user credentials or hosted model service and produces repeatable story steps.
- Image updates go through a separate branch and draft pull request so a person
  can inspect generated assets before they land.
- The privacy gate checks both rendered page text and output bytes before
  deliverables are accepted.

## Test plan

- Run `python scripts/readme_shots/run.py --out <directory>` on macOS and verify
  that the scripted story completes, all eight views and video assets are
  saved, the manifest contains video hashes, and the privacy gate passes.
- Verify the pull request workflow's `readme-shots/capture` job completes and
  uploads the stills, videos, poster, and manifest without running the proposal
  job. Verify the MP4/WebM duration and that site-side validation accepts the
  stills and sampled video frames.
- Dispatch from a stable release tag with proposing enabled and verify that
  changed images are pushed to a separate branch for draft review.
- Dispatch with proposing disabled and verify that capture does not push an
  image branch.

## Docs and changelog fragment

- `scripts/readme_shots/README.md` documents local capture, options, outputs,
  and known visual blemishes.
- `docs/release-process.md` includes the post-release screenshot workflow in
  the release checklist.
- `changes/1846.added.md` records the user-visible release screenshot
  automation.

## Open questions

None.
