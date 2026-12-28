# Phone locale in phone-originated turn context

Issue: #2171  
Status: Implemented  
Owner: PhoneLink and engine maintainers  
Priority score: 13.5 | Blocks go-live: no

## Problem

Issue #2171 reports answers about time and language can use the computer's
locale when the user is chatting from a phone. Frequency is not measured.

## Goal and non-goals

When a phone sends a chat turn, give the model that phone's current time zone
and preferred language as a short model-only context line. Desktop turns receive
no phone locale. This does not add a settings screen or expose other device
details.

## Value and priority

| Factor | Scale | Score | Why |
|---|---|---:|---|
| Value | 1–5 | 3 | Fixes misleading time and language answers on the phone. |
| Reach | 1–5 | 3 | Applies to people using PhoneLink chat. |
| Confidence | 1–3 | 3 | Requested directly in issue #2171. |
| Effort | 1, 2, 3, 5, 8 | 2 | Adds two hello fields, stored state, and turn context. |
| Upkeep | 0–2 | 0 | Uses standard browser locale APIs and existing protocol. |

Priority score = 3 × 3 × 3 / (2 + 0) = 13.5.

## User experience

Pairing and chat screens do not change. A phone-sent turn receives one short
model-only context line; desktop turns do not. Missing or malformed optional
fields do not prevent pairing. No added requests, polling, or screen budget.
Accessibility is unchanged.

## Surfaces

- **Web UI and phone:** The phone transport hello includes locale; no visible
  UI changes.
- **TUI:** N/A: the context applies to PhoneLink-originated turns.
- **CLI and slash commands:** N/A.
- **Desktop and mobile wrappers:** Existing PhoneLink wrappers use the browser
  `Intl` and `navigator` locale APIs.
- **Agents and hub:** The locale line is available to the active model turn;
  it is not sent to other agents.
- **Engine routes and hook events:** Existing authenticated PhoneLink request
  context identifies phone-originated messages; no event is added.

## What people see

No new UI or copy. The model-only line is `The user is on their phone: time
zone <IANA name>, language <BCP 47 tag>.`

## Contract

`phone_session` hello optionally carries `timezone` and `language`. The phone
uses `Intl.DateTimeFormat().resolvedOptions().timeZone` and `navigator.language`.
The engine validates shape and length, stores both values on the linked phone
record and existing `SessionReadContext`, and refreshes them on each hello.
Invalid or absent values are dropped. Existing phones can omit both. The
engine's per-turn model-only injection rail adds the context only when the
authenticated request carries the existing phone `SessionReadContext`.

## Configuration

N/A: values come from the phone's current browser locale and are not settings.

## Packaging

Core PhoneLink protocol in `packages/kollabor-webui/frontend` and
`packages/kollabor-engine`.

## Security and privacy

Only the phone time zone and language are added. They travel inside the existing
authenticated PhoneLink hello. The engine validates their shape and caps their
length before storage. The turn context is generated from server-held phone
state; request content cannot supply it. The values stay on the computer and in
the model context for phone-originated turns.

## Scenarios

- If a phone reports `Asia/Tokyo` and `ja-JP`, then its next turn gets those
  values in the model-only context line.
- If a computer user sends a turn, then it receives no phone locale line.
- If a phone omits either field, then it still pairs and the missing value is
  omitted from context.
- If a hello contains malformed or overlong values, then the invalid values
  are dropped and the phone remains paired.
- If a phone reconnects with a new locale, then its saved metadata and turn
  context use the new values.

## Failure modes

- The browser has no resolved time zone: the phone omits that field.
- The browser has no language string: the phone omits that field.
- A field has invalid syntax: the engine drops it.
- A field exceeds its cap: the engine drops it.
- An older phone omits both fields: pairing proceeds without locale context.
- A computer-originated request has no phone context: no locale is injected.

## Decisions

- Locale fields remain optional so existing phone builds continue to pair.
  Decided in the #2171 writer brief.
- Reuse the server-owned `SessionReadContext` phone marker. Decided in the
  #2171 writer brief.
- Use the existing model-only injected-context rail so the line does not alter
  displayed or stored user message text.

## Build plan

One lane owns the PhoneLink hello, engine phone metadata and message context,
issue-named tests, this spec, and `changes/2171.added.md`.

## Test plan

- `packages/kollabor-webui/frontend/tests/phone-locale-2171.test.ts` checks both
  hello fields.
- `packages/kollabor-engine/tests/test_issue_2171_phone_locale.py` checks
  storage and update, phone-only context, validation, and omission compatibility.
- Run each new test file 20 times, existing PhoneLink engine tests, and frontend
  PhoneLink tests. A physical phone check is separate from unit evidence.

## Measuring success

The frontend test observes both fields in hello. Engine tests observe saved
locale updates and a model-only line for phone turns only.

## Docs, site and changelog

Update this spec and add `changes/2171.added.md`. No other product copy changes.

## Open questions

None.
