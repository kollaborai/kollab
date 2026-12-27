# Phone links to the computer

Issue: #2172
Status: Implemented
Owner: PhoneLink
Priority score: 3 | Blocks go-live: no

## Problem
A reported phone chat link to a computer-local page does nothing, as do other HTTP links. The frequency is unknown.

## Goal and non-goals
Open ordinary web links on the phone and give a safe choice for links to the computer. File paths are outside this change.

## Value and priority
| Factor | Scale | Score | Why |
|---|---|---|---|
| Value | 1–5 | 3 | Restores links used in chat. |
| Reach | 1–5 | 2 | Relevant to phone users sharing local services. |
| Confidence | 1–3 | 2 | The failure was reported and reproduced. |
| Effort | 1–8 | 3 | Crosses phone, UI and engine. |
| Upkeep | 0–2 | 1 | The route and address rules need maintenance. |

Priority = 3 × 2 × 2 / (3 + 1) = 3.

## User experience
Tap a local link to see its address, Open on Computer and Copy Link. A remote agent's chat offers only Copy Link. The dialog opens without a request; opening the address sends one request with a small response and no polling. Buttons and dialog use the shared accessible components and fit a phone screen. Failure keeps the dialog open with a message. Ordinary links retain their normal navigation.

## Surfaces
- Phone: dialog at 390 px. Computer web UI at 390, 820 and 1280 px retains normal links.
- TUI, CLI, slash commands and pipe mode: N/A; no changes.
- Desktop and phone wrappers: the phone wrapper opens HTTP links externally; desktop retains its existing behavior.
- Agents and hub: the chat's device identity determines whether opening on the paired computer is offered.
- Engine: authenticated `POST /open-on-computer`; no new hook events.

## What people see
The dialog title is “This address runs on your computer”; actions are “Open on Computer” and “Copy Link”. Success says “Opened on your computer.” Failure says “Your computer could not open this address.”

## Contract
The route accepts JSON `url` and opens only HTTP(S) localhost, subdomains of localhost, 127/8, 0.0.0.0, :: and ::1. It refuses other addresses and reports browser failure. The engine owns validation and the browser call; the web UI owns the dialog and session context; the phone wrapper owns external navigation.

## Configuration
N/A: no settings. The address restriction is fixed to preserve the route's local-only contract.

## Packaging
Core engine, web UI and phone wrapper: the behavior is part of ordinary chat navigation.

## Security and privacy
The authenticated phone asks its paired computer to open a URL. Only local addresses pass the engine validation; arbitrary remote pages and other schemes are rejected. No credentials are stored. The existing PhoneLink tunnel carries the request.

## Scenarios
If the address is local and the chat runs on the paired computer, the person can open or copy it. If the chat runs on another computer, the person can copy it only. If the address is not local, the phone browser opens it normally.

## Failure modes
- Malformed URL: refused by the engine.
- Nonlocal URL: refused by the engine.
- Unsupported scheme: refused by the engine.
- Browser unavailable: the dialog remains and reports failure.
- Connection failure: the dialog remains and reports failure.
- Clipboard unavailable: the dialog reports that copying failed.

## Decisions
The issue specifies the address ranges, the remote-chat restriction, and the text. The implementation uses the existing engine authentication and dialog components.

## Build plan
One lane owns engine validation, phone navigation, chat dialog, tests and documentation; no independent lane is needed.

## Test plan
Red-first route and rendered-link tests cover valid and refused addresses, success, failure, remote chat and desktop. A browser proof stages a phone link at 390 px. Sweep both phone navigation callbacks and the PhoneLink route list. Physical phone verification remains a release-device check; no TUI change needs a tmux proof.

## Measuring success
The route and UI regression tests pass and the 390 px proof shows both actions. No usage telemetry is added.

## Docs, site and changelog
Update PhoneLink documentation and add the issue fragment. No site, Learn or What's New change is needed for this focused fix.

## Open questions
None.
