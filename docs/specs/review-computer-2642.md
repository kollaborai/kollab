# Hosted review computer

Issue: #2642, #3303
Status: Implemented
Owner: Mobile release
Priority score: 5 x 1 x 3 / (2 + 1) = 5 | Blocks go-live: yes

## Problem
App Store and Play reviewers need a reachable Kollab computer to try real pairing. The in-app demo (#2148) covers only its own sample project. The first version of this recipe could not be paired at all (#3303).

## Goal and non-goals
Give a reviewer a disposable computer for pairing, chat, terminal and files. This does not add a public hosted service or change ordinary phone approvals.

## Value and priority

| Factor | Scale | Score | Why |
|---|---|---:|---|
| Value | 1–5 | 5 | Unlocks end-to-end store review |
| Reach | 1–5 | 1 | Store reviewers per submission |
| Confidence | 1–3 | 3 | Explicit issue contract |
| Effort | 1–8 | 2 | Existing PhoneLink and scripted model |
| Upkeep | 0–2 | 1 | Keep it running during a review |

## User experience
- The operator builds the image from a release tag or a commit, makes the pairing link once and starts the computer (`scripts/review_computer/README.md`).
- The reviewer opens Kollab, taps **Pair a Computer** and scans the QR code or pastes the link. No approval is needed. The phone opens in a chat with one agent.
- The agent answers every message with one real command, `git diff`, and an explanation that says its answers are scripted.
- Loading, empty and error states are the existing PhoneLink screens and messages.
- Accessibility: existing phone pairing controls and labels remain in use.
- Remote budget: no new phone request.

## Surfaces
- Web UI at 1280, 820 and 390 px: none changed.
- Phone over PhoneLink: accepts a marked review link with a long expiry. All other links stay valid for five minutes.
- TUI, CLI flags, slash commands, desktop wrappers and hub: none changed.
- Engine routes: `POST /phonelink/review-invite`, local-only like the other management routes. No token or link is added to events.

## What people see
The reviewer uses **Pair a Computer**, then the existing chat, terminal and files screens. `docs/store/review-notes.md` holds the steps they get. The link and the QR code go only into the store pages.

## Contract
- `KOLLAB_REVIEW_PAIRING_TOKEN` is read by `PhoneLink`. `POST /phonelink/review-invite` accepts `{"token":"..."}` and returns the ordinary invite response with a review marker in the link. The comparison takes constant time. Only phones on that link are approved automatically.
- The seed volume holds the computer's identity, its relay membership and the link. `review seed` fills it once and refuses to replace it.
- Every start copies the seed into memory. The link stays the same, and nothing a reviewer did is left.
- The computer starts clean by itself when the phone is unpaired, when another phone keeps asking and the last one is gone, when the phone that used it has been gone for an hour, and when it lost the relay for three minutes. It never does so while a phone is connected.

## Configuration
- `.env` beside `compose.yml`: `KOLLAB_REF` and `KOLLAB_REVIEW_PAIRING_TOKEN`. Both are required.
- The link and the token belong to one seed. A new seed makes a new link.

## Packaging
Core engine behavior plus the container recipe in `scripts/review_computer/`. Auto-approval belongs in PhoneLink because that owns invite and approval records.

## Security and privacy
- A reviewer gets a real shell, so the container is the boundary. `review.py` starts as root, loads a firewall that allows DNS and the relay only, and then becomes an ordinary user. It stops if the firewall does not load.
- That user has no capabilities and cannot gain any. The disk and the seed are read-only, there are no open ports and no host folders, and memory, processor and process counts are limited.
- No provider account, key or model is inside.
- The relay sees its usual connection metadata. Phone content stays end-to-end encrypted.

## Scenarios
- If the token is unset, then no review link can be made and all phones need manual approval.
- If a phone uses the link, then it is approved without a person.
- If a phone uses a normal QR link, then a person must approve it even while review pairing is enabled.
- If the reviewer unpairs or reinstalls the app, then the same link pairs again.
- If a second phone uses the link while the first is connected, then it waits until the first one leaves.
- If the computer restarts, then the link still works and the project is new.

## Failure modes
- Wrong or missing token: the route refuses without showing the configured value.
- Relay unreachable: the computer retries, and starts clean every few minutes until the relay is back.
- The reviewer breaks the project or the home folder: it stays inside memory and is gone at the next start.
- The network cannot be closed: the computer does not start.
- The link leaks: remove the volume and make a new seed. The old link is dead.
- The computer is down: the in-app demo still works.

## Decisions
- One permanent link instead of one per start, because review notes cannot be edited while a reviewer reads them.
- The home folder and the project live in memory, so a restart is the reset and no cleanup code is needed.
- The computer restarts itself instead of using a timer, so it never resets under a reviewer.
- One phone per link stays an engine rule. A tester with two devices gets a second computer.

## Test plan
- `tests/unit/test_issue_2642_review_token.py` covers the token and scoped auto-approval.
- `tests/unit/test_issue_3303_review_computer.py` covers when it starts clean, the firewall rules, the order of closing the network and leaving root, the seed rules and the container's limits.
- Before a submission, pair a phone with the real link and follow `docs/store/review-notes.md`.

## Measuring success
One store reviewer completes pairing, chat, terminal and file access.

## Docs, site and changelog
`docs/store/review-notes.md`, this spec, `scripts/review_computer/README.md` and `changes/3303.fixed.md`. No site or in-app Learn changes.

## Open questions
None.
