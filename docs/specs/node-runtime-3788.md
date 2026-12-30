# Private Node.js runtime

Issue: #3788  
Status: Implemented  
Owner: Runtime  
Priority score: 4 | Blocks go-live: no

## Problem
The adapters need Node.js, but the runtime finder cannot provision it when absent.

## Goal and non-goals
Provide an independently callable private installer. Connecting it to UI is out of scope.

## Value and priority
Value 4, reach 2, confidence 1, effort 1, upkeep 1: 4 x 2 x 1 / (1 + 1) = 4. Estimates are based on the issue.

## User experience
A future caller starts installation and reports its result. This change adds no interface or network requests on startup; accessibility and screen budgets are unaffected.

## Surfaces
No UI, CLI, agent, route, or hook changes. The runtime module provides the installer to future callers.

## What people see
No new visible labels or screens.

## Contract
The runtime installs the pinned version under the user's local data directory, verifies its archive, starts the unpacked node once, and returns its node path. Discovery checks this location after existing installations. Errors carry a reason.

## Configuration
The version and checksums are fixed in code. There are no new settings.

## Packaging
Core runtime, shared by adapter callers.

## Security and privacy
The official download receives the ordinary network request. Verify its pinned digest before safe extraction. No credentials are sent.

## Scenarios
If a usable system installation exists, discovery prefers it. If none exists and the private install succeeds, discovery finds that installation and its npm.

## Failure modes
Offline, checksum mismatch, insufficient space, unsupported platform, and other failures each produce an error without a partial target.

## Decisions
The issue specifies the version, checksums, private location, and no automatic UI integration. The version is 24 and not 26: Node.js 26 for Linux needs libatomic, which small systems do not have.

## Build plan
One runtime lane implements installation, discovery, tests, and documentation. A separate issue connects the installer to a button.

## Test plan
Use a local archive server to exercise installation, discovery, idempotence and failure cases without internet access.

## Measuring success
The regression suite passes on supported archive layouts; no runtime telemetry is added.

## Docs, site and changelog
Document the private runtime in the app feature documentation and record the change in the issue fragment. No site or in-app copy changes.

## Open questions
None.
