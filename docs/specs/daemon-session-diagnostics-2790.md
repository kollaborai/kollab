# Daemon session diagnostics

Issue: #2790
Status: Implemented
Owner: Web UI and state service
Priority score: 13.5 | Blocks go-live: no

## Problem
The Session card cannot show when its daemon restarted. A reported sleep period also revealed that monotonic uptime can omit sleep.

## Goal and non-goals
Show the selected daemon's start and elapsed lifetime; memory and session counts are outside this change.

## Value and priority
| Factor | Score | Why |
|---|---:|---|
| Value | 3 | Helps diagnose restarts |
| Reach | 3 | Useful to people inspecting sessions |
| Confidence | 3 | Requested with a measured sleep discrepancy |
| Effort | 1 | Existing state already carries uptime |
| Upkeep | 1 | Small display and clock calculation |

## User experience
Open Agent Settings, Session. While state loads the card shows refreshing; on failure it shows no live state. The background process line shows local date, timezone and elapsed time or an unavailable message. It updates once a minute while mounted without network polling. No new sequential request or response bytes are needed. Existing controls and text remain accessible to keyboard and screen readers.

## Surfaces
Web, desktop and phone show the same card at all widths. The terminal's system view receives corrected uptime. CLI, agents, hub events and routes do not change; remote state remains attributed to the selected session.

## What people see
Background process: Running since a local date and timezone with elapsed time, or Start time not available.

## Contract
LocalStateService reports the larger elapsed wall and monotonic clock deltas in the existing system.daemon_uptime_seconds field. The Session card derives the start from the response receipt time and updates elapsed time locally. No protocol fields are added.

## Configuration
No new settings: the calculation and one-minute refresh are fixed.

## Packaging
Core state and bundled web frontend use the existing session state path.

## Security and privacy
No new data leaves the host and no credentials are displayed; remote sessions use their own existing state response.

## Scenarios
If the host sleeps, elapsed wall time includes sleep. If its clock goes backwards, monotonic time supplies the lower bound. If the daemon restarts, its next response replaces the displayed start. If another device hosts the session, its uptime is used with the browser's receipt clock.

## Failure modes
Missing, zero, invalid or unsupported uptime shows unavailable; failed refresh clears the prior value; disconnected sessions show no live state. An older remote daemon may omit sleep from its reported uptime. Clock changes forward on the daemon can overstate lifetime. Network delay makes the estimated start slightly late.

## Decisions
The issue specifies using existing uptime, receipt time and no extra polling; additional statistics are deferred because they require protocol fields.

## Build plan
One lane owns the state calculation, Session card, tests and documentation; it has no dependencies.

## Test plan
Exercise sleep and clock rollback in the state service; render the card with fixed clock, remote session, missing data, refresh and failure. A browser proof stages a state response and captures the card.

## Measuring success
The displayed lifetime follows the daemon response across refresh and increases by a minute without another request; test with a fixed browser clock.

## Docs, site and changelog
Update the web settings guide and issue changelog fragment. No site or in-app help change is needed.

## Open questions
None.
