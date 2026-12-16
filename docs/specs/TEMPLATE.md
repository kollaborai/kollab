# <Feature name>

Issue: #<number>  
Status: Draft | Approved | Implemented  
Owner: <role or team>  
Priority score: <from "Value and priority"> | Blocks go-live: yes / no

Answer every section. Write "N/A: <why>" when a section does not apply; a blank
section means the spec is not ready for review.

## Problem
Who has the problem, how often, and what evidence shows it (a report, a
measurement, a log, a screenshot)? Separate what was measured from what is assumed.

## Goal and non-goals
State the outcome a person will feel, and the boundaries.

## Value and priority
Score the feature so it can be ranked against other specs. Use whole numbers.

| Factor | Scale | Score | Why |
|---|---|---|---|
| Value | 1 nice to have, 3 removes a real pain, 5 unlocks something people cannot do today | | |
| Reach | 1 rare or few people, 3 weekly, 5 every day for most people | | |
| Confidence | 1 a guess, 2 some evidence, 3 measured or asked for by people who use it | | |
| Effort | 1 under a day, 2 a few days, 3 a week, 5 several weeks, 8 a month or more | | |
| Upkeep | 0 none, 1 some ongoing care, 2 needs regular attention or on-call | | |

Priority score = Value x Reach x Confidence / (Effort + Upkeep). A spec that
blocks go-live ranks above every spec that does not; inside each group the
higher score goes first, and on a tie the smaller Effort goes first.

## User experience
- Who uses it, and the journey before and after, step by step.
- What shows while it loads, when it is empty, and when it fails.
- Remote budget for each screen it touches, as the phone sees it over PhoneLink:
  requests that run one after another before something shows, the largest
  response in KiB, and anything that polls (and whether it stops when hidden).
- Accessibility: keyboard, screen reader labels, touch targets on a phone.

## Surfaces
For each, say what changes, or N/A:
- Web UI at 1280, 820 and 390 px, and the phone over PhoneLink.
- TUI: commands, status widgets, modals (follow the coordinator rules in CLAUDE.md).
- CLI flags, slash commands and pipe mode.
- Desktop app (Kollab.app) and the iOS / Android wrappers.
- Agents and the hub: do agents use it (a tool, a prompt section in
  `bundles/agents/`, a skill in `bundles/skills/`)? Does it reach remote computers?
- Engine routes and hook events: which events it emits, so plugins can attach.

## What people see
Exact labels, screens, commands, and messages.

## Contract
Routes, data shapes, owning files, and the package each piece belongs in.

## Configuration
- What is a setting, with key, default, and where it is saved (global or project).
- How a person changes it: `/config`, a settings panel, an environment variable.
- What stays fixed in code, and why it is not a setting.

## Packaging
Core, a bundled plugin, an optional plugin, or a separate app, and why. A
feature that only some people want and that can live on the hook system
starts as a plugin.

## Security and privacy
Trust boundaries crossed, secrets touched, what leaves this computer, and what
the relay can see.

## Scenarios
Use "if X and Y, then Z"; cover both directions of the effect.

## Failure modes
Name at least five failures and what happens for each.

## Decisions
For each decision, name who decided and why.

## Build plan
Split the work into lanes an agent can take one at a time: for each lane, the
files it owns, what it delivers, and what it waits on. Lanes that share no
files can run at once.

## Test plan
Red-first test names, tmux spec, live proof (on the phone when the phone is
affected), and sibling surfaces to sweep.

## Measuring success
The number that shows it worked, how it is measured, and on which device.

## Docs, site and changelog
- Repository docs: README, `docs/` pages, `docs/reference/agent-guide/`, CLAUDE.md.
- In the app: Learn topics, What's New, help text.
- kollabor.ai: the landing page, its docs, screenshots and the demo video.
- The `changes/<issue>.<section>.md` entry.

## Open questions
Record only real unresolved decisions; otherwise write "None."
