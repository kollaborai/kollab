# Hosted review computer

Issue: #2642  
Status: Draft  
Owner: Mobile release  
Priority score: 5 x 1 x 3 / (2 + 1) = 5 | Blocks go-live: yes

## Problem
App Store and Play reviewers need a reachable Kollab computer to try real pairing. Issue #2642 reports this blocker; the in-app demo (#2148) covers only its own demo experience.

## Goal and non-goals
Give a reviewer a disposable computer for pairing, chat, terminal and files. This does not add a public hosted service or change ordinary phone approvals.

## Value and priority

| Factor | Scale | Score | Why |
|---|---|---:|---|
| Value | 1–5 | 5 | Unlocks end-to-end store review |
| Reach | 1–5 | 1 | Store reviewers per submission |
| Confidence | 1–3 | 3 | Explicit issue contract |
| Effort | 1–8 | 2 | Existing PhoneLink and scripted model |
| Upkeep | 0–2 | 1 | Rotate secret and monitor review window |

## User experience
- Operator provisions the image from a release tag, sets `KOLLAB_REVIEW_PAIRING_TOKEN`, and retrieves the review invite through the local PhoneLink endpoint.
- Reviewer opens Kollab, taps **Pair a Computer**, and scans the QR code or types its pairing code. The review invite is approved automatically; the reviewer can use chat, terminal and files.
- Each invite is permanent for that token. Reset clears the scratch home and project; hourly reset is documented for deployment.
- Loading, empty and error states are the existing PhoneLink screens and messages. This does not add phone polling or extra remote requests.
- Accessibility: existing phone pairing controls and labels remain in use.
- Remote budget: no new phone UI request; normal PhoneLink pairing requests and response sizes apply.

## Surfaces
- Web UI at 1280, 820 and 390 px: local PhoneLink management route only; existing panel layout.
- Phone over PhoneLink: accepts a marked review invite with a long expiry; all other invite validation remains five minutes.
- TUI, CLI flags, slash commands, desktop wrappers, agents and hub: no new user-facing surfaces; the container starts a scripted local agent.
- Engine routes: `POST /phonelink/review-invite`, local-only like other management routes. Existing PhoneLink events remain; no token or invite token is added to events.

## What people see
The reviewer uses **Pair a Computer**, then the existing chat, terminal and files screens. Store notes provide the QR/link or pairing code separately for each submission.

## Contract
`KOLLAB_REVIEW_PAIRING_TOKEN` is read by `PhoneLink`. `POST /phonelink/review-invite` accepts `{"token":"..."}` and returns the ordinary invite response (`id`, `name`, `expires_at`, `fingerprint`, `link`, `qr_svg`) with a review marker in the link. Token comparison uses constant-time equality. A marked invite is tagged internally with a token digest, never the raw token. Only peers on that invite auto-approve. Normal `/phonelink/phones` invites remain pending.

## Configuration
- Environment variable `KOLLAB_REVIEW_PAIRING_TOKEN`; unset by default and read at engine startup.
- The review container sets `KOLLAB_DEMO_REVIEW_WORKSPACE=1` so its scripted model can answer short unscripted reviewer messages; README screenshot runs leave this unset and silent outside their scripted turns.
- Deployment supplies the review pairing token as a secret. Rotate it for each submission; never put it in App Review notes.
- The invite marker and far-future expiry are fixed protocol metadata so the current phone app can distinguish the persistent invite.

## Packaging
Core engine behavior plus `scripts/review_computer/` container recipe. Auto-approval belongs in PhoneLink because that owns invite and approval records.

## Security and privacy
The local route is protected by the existing loopback management guard and requires the configured token. The token is neither returned nor written to logs/events. The relay can observe its existing connection metadata; phone content remains end-to-end encrypted. Container has no host mounts and uses a disposable HOME and project.

## Scenarios
- If the token is unset, then no review invite is created and all phone invites use manual approval.
- If a correct token requests the review invite and a phone uses it, then that phone is auto-approved.
- If a wrong or empty token requests it, then the request fails without an invite.
- If a phone uses a normal QR invite, then a person must approve it even while review pairing is enabled.
- If the review computer resets, then HOME and project data are removed and a new invite is created when requested.

## Failure modes
- Missing token: endpoint rejects the request; normal pairing remains available.
- Wrong token: endpoint rejects it without disclosing the configured value.
- Relay unavailable: invite creation fails through existing PhoneLink error handling.
- Phone uses an expired ordinary invite: existing expiry message asks for a fresh QR.
- Review image stops: healthcheck fails; the in-app demo remains available.
- Destructive terminal command: disposable container state is removed by hourly reset.
- Token leak: rotate the deployment secret and recreate the disposable container.

## Decisions
- Use an environment secret because deployment rotates it per submission without saving it in config.
- Keep a long-lived invite distinguishable in the pairing link so phone expiry validation remains strict for ordinary invites.
- Keep auto-approval scoped to a marked invite record, never a global token switch for normal invites.

## Build plan
- PhoneLink lane: environment token, review invite endpoint, scoped auto-approval and unit coverage.
- Container lane: release-tag image, isolated run/reset/healthcheck scripts and operating README.
- Store lane: reviewer pairing steps and release changelog.

## Test plan
Red-first `tests/unit/test_issue_2642_review_token.py`; repeat twenty times. Run PhoneLink-related unit tests and changelog checks. Shell syntax check the image scripts; build image if under fifteen minutes. Live phone pairing remains a deployment check.

## Measuring success
One store reviewer completes pairing, chat, terminal and file access; hourly reset and healthcheck operate during the review window.

## Docs, site and changelog
Update `docs/store/review-notes.md`, this spec, `scripts/review_computer/README.md`, and `changes/2642.added.md`. No site or in-app Learn changes.

## Open questions
None.
