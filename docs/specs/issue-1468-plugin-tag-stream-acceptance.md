# Plugin message tag stream browser acceptance

Issue: #1468  
Status: Implemented  
Owner: Web UI

## Problem
A plugin tag may arrive in an assistant message over multiple stream events. Unit tests cover the renderer while a tag is open, but there is no persistent browser acceptance proof for the completed tag in the real chat thread.

## Goal and non-goals
Keep a browser proof that stages an open plugin tag, appends its closing tag, and verifies the completed plugin rendering in the chat thread at desktop, tablet, and phone widths. This adds coverage only; it does not change rendering behavior or assert what raw open-tag text looks like while streaming. That behavior is tracked by issue #1444.

## What people see
The proof screenshot shows a plugin-rendered card in an assistant reply followed by an ordinary assistant message. At widths 1440, 820, and 390 pixels, both messages remain within the viewport.

## Contract
The acceptance fixture registers a throwaway plugin record with a `card` tag renderer. The browser proof sends a running assistant row containing `<card>` without its close tag, appends `</card>` in a later stream event, and sends a second plain-text assistant row. The live chat store, thread, and `PluginTaggedText` renderer handle those events. The proof saves one screenshot per viewport in the selected output directory and fails on horizontal overflow or browser errors.

## Scenarios
- If the streamed row receives the opening tag and content before the close event, then the later appended close event completes the tag and the plugin renderer displays its content.
- If the following assistant row contains ordinary text, then it remains visible after the plugin-rendered message.
- If either message is rendered at 1440, 820, or 390 pixels wide, then the document does not overflow horizontally.
- If the browser emits a page error or console error during the proof, then the acceptance command fails.
- If screenshot output is requested, then the proof saves a screenshot for each viewport after both messages are visible.

## Failure modes
- Missing tag registration leaves the expected plugin renderer output absent and fails the assertion.
- A stream append that does not complete the tag leaves the expected renderer output absent and fails the assertion.
- A chat thread update that drops the later plain message fails its visibility assertion.
- Responsive overflow at any captured width fails the dimension assertion.
- A browser page or console error fails the proof.
- A screenshot write failure fails the proof rather than reporting a successful capture.

## Decisions
The issue author requested a browser acceptance test; this spec follows the issue's three viewport sizes and deliberately leaves half-open raw-text behavior to #1444. The test registers the throwaway plugin directly in the frontend registry and uses the existing chat-store browser fixture, avoiding a second plugin service or model provider.

## Test plan
Run the web UI frontend typecheck, unit suite, non-Vitest Node suite, production build, and `tests/acceptance/issue-1468-plugin-tag-stream.browser.mjs` against the built output directory. The browser proof captures `issue-1468-plugin-tag-stream-1440.png`, `issue-1468-plugin-tag-stream-820.png`, and `issue-1468-plugin-tag-stream-390.png`.

## Docs and changelog fragment
This spec documents the acceptance contract. `changes/1468.added.md` records the permanent browser coverage.

## Open questions
None.
