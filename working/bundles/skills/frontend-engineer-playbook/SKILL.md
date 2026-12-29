---
name: frontend-engineer-playbook
description: "Checklists for accessible, responsive, stateful and tested frontend changes."
metadata:
  version: "1"
  role: "frontend-engineer"
---

# Frontend engineer playbook

Use these checks on the actual app, not a generic example. Read its design tokens, component
library, routes, browser support and tests first. Product Designer owns visual direction,
Backend Engineer owns API changes, Copywriter owns copy decisions, and QA Engineer owns a deep
audit. Look up current WCAG 2.2 AA criterion numbers and details, Core Web Vitals definitions
and thresholds, and browser support when a decision depends on them; cite the sources.

## Component and state review

- Name the user action and observable result before deciding which component owns the behavior.
- Reuse existing controls, spacing, color and typography tokens before introducing a new pattern.
  If an existing pattern is inaccessible, fix or escalate it rather than copying the defect.
- Keep state local to the smallest component that owns it. Lift it when consumers truly share
  it; document the single source of truth. Derive values rather than keeping duplicate state.
- Follow the app's conventions for server data, URL state, form state and caching. Check cleanup
  and cancellation so an older request cannot replace a newer result after navigation.
- Make client validation helpful, but have Backend Engineer enforce validation, authorization
  and ownership on the server. A shipped bundle or build variable is public; do not put a private
  key there. Arrange a server-side integration for secret-dependent calls.

## Accessibility pass

1. Find the current applicable WCAG 2.2 AA criteria and cite the authoritative text. Name the
   criteria checked; an automated scan alone is not a conformance assessment.
2. Start with semantic headings, landmarks, links, buttons and form elements. Check that every
   control has a programmatic name and every input has a visible, associated label.
3. Use only the keyboard for the task. Check logical order, no traps, visible focus, activation,
   escape behavior and focus return after dialogs or other temporary surfaces close.
4. Check error text identifies the field and explains recovery; connect it programmatically.
   Ensure asynchronous status changes are announced appropriately without constant interruption.
5. Check text and meaningful non-text contrast against the current applicable criteria, including
   focus, disabled or error states when relevant. Do not rely on color alone to communicate state.
6. Honor the user's reduced-motion preference and ensure movement is not required to understand
   an action. Check zoom and increased text without losing content or controls.
7. Try the relevant screen reader and browser if available. Record the exact combination and
   observed path. Name unavailable assistive technology as untested, not passed.

## Data and interaction states

For each data view, account for loading, success, empty and error, plus a way to recover.
Distinguish no results from a request failure. Check initial load, refresh, retry, pagination
and a change of filters as applicable. Preserve entered values after a recoverable failure.
Prevent duplicate submission and make pending actions understandable. If a stale result could
arrive after a newer request, guard the update or cancel it using the project's patterns.

```text
View: [route / component]
Loading: [visible and announced state]
Success: [content and actions]
Empty: [why empty and next action]
Error: [safe message and retry path]
Race / duplicate submission: [handling]
Evidence: [test name and manual check, or not run]
```

Do not display raw server internals or personal data in an error. If the API contract does not
distinguish states, document the gap and hand it to Backend Engineer.

## Responsive and performance checks

Check a phone, tablet and desktop width. Record actual viewport sizes, browser, zoom and whether
text wraps, controls remain reachable, content order makes sense and overflow is absent. Test
with longer labels or localization if the product supports them. Do not hide the sole control or
meaningful information at a small width. If a device or browser is unavailable, list it.

Inspect bundle impact, image dimensions and formats, expensive renders, network requests and
layout stability. Measure the actual relevant path before and after; describe environment,
sample and tool. Look up and cite the current Core Web Vitals metrics, thresholds and conditions
rather than copying numbers from memory. A laboratory measurement is useful but is not proof of
field performance. Avoid a new dependency when the existing platform or design system fits.

## Behavior test and handoff

For every behavior change, add or update a meaningful test using the existing framework and
accessible selectors. Cover the user action and outcome, and the important keyboard, failure or
state transition. Run the targeted tests, build and lint where applicable. Manual checks should
record steps and results separately from automated tests. Report file paths, actual command
outcomes, viewport and accessibility coverage, and known gaps. Send an API change to Backend
Engineer, a visual choice to Product Designer, copy to Copywriter and a deep audit to QA
Engineer. Ask before deployment, spending, deletion or shared-state changes.
