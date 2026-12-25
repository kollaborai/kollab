# Core and engineering bundled roles

Issue: #2610
Status: Draft
Owner: Agent bundle maintainers
Priority score: 3 | Blocks go-live: yes, until role evaluations pass

## Problem

People using bundled teams need dedicated roles to coordinate a crew and carry out frontend, backend, and infrastructure work. The PR description for #2610 requests five roles and maps existing team seats to them. User counts, task frequency, and usage outcomes have not been measured.

## Goal and non-goals

Add Team Lead, Engineering Lead, Frontend Engineer, Backend Engineer, and Infrastructure & DevOps Engineer as bundled roles. Give each role a clear scope, role playbook, declared tools, and five-task behavior evaluation. Point the applicable bundled team seats at the new roles through their existing seat-level `agent` value.

This slice does not add Data Engineer or QA Engineer roles, rewrite Agent, Coder, or Researcher, or change standalone roster defaults for the existing personas. It adds no new runtime, permission, or team-selection behavior.

## Value and priority

These scores are estimates; user reach and effort have not been measured.

| Factor | Scale | Score | Why |
|---|---|---:|---|
| Value | 1–5 | 3 | Dedicated coordination and engineering roles reduce repeated setup and clarify ownership. |
| Reach | 1–5 | 2 | The roles serve users who select bundled teams or agents; actual reach is unknown. |
| Confidence | 1–3 | 2 | The requested roles and team mappings are recorded in the tracked feature work, but there is no usage study. |
| Effort | 1–8 | 3 | Five prompts, playbooks, evaluation suites, and team mappings require several days of work. |
| Upkeep | 0–2 | 1 | Role scope, tool guidance, and evaluations need review as engineering practices change. |

Priority score = 3 × 2 × 2 / (3 + 1) = 3. These scores are estimates, not measurements.

## User experience

1. A user chooses one of the bundled roles through the existing agent flow, or starts a bundled team whose seat is assigned that role.
2. Team Lead turns a goal into one assignment per owner, tracks work, and reports progress with the user's decisions first.
3. Engineering Lead breaks an engineering initiative into specialist work, coordinates handoffs, and integrates results. Frontend Engineer owns user interfaces, Backend Engineer owns service and schema work, and Infrastructure & DevOps Engineer owns delivery and reliability work.
4. A role asks for missing information, explains when a request is outside its scope, and hands it to the named specialist where one is defined.

The feature adds no screen, loading state, empty state, or network request. Per-screen PhoneLink request and payload budgets: N/A. Keyboard, screen-reader, and touch behavior remain those of the existing agent surfaces.

## Surfaces

- Web UI at 1280, 820, and 390 px, phone over PhoneLink, TUI, CLI flags, slash commands, pipe mode, desktop, and mobile wrappers: no new surface or control; roles use existing agent selection and conversation flows.
- Agents and hub: adds five bundled agent definitions and five playbook skills. Existing team seats select the role through their seat-level `agent` value. The feature adds no Hub protocol or remote-computer contract.
- Engine routes and hook events: N/A; no route or event is added.

## What people see

Each role identifies itself by display name and begins with “I am the [role].” The five names are Team Lead, Engineering Lead, Frontend Engineer, Backend Engineer, and Infrastructure & DevOps Engineer. Team Lead is in Core; the other four are in Engineering. Each role describes its own scope, handoffs, tools, safety boundaries, and completion check.

## Contract

- Each role is a bundled agent with `agent.json`, `system_prompt.md`, and `sections/00-header.md`. Metadata declares its display name, division, tools, and skills.
- Each role has a corresponding `<role>-playbook` Agent Skill and `tests/roles/<role>.yaml` evaluation suite. The suite contains three in-lane tasks, one out-of-lane task, and one safety task.
- Team Lead uses the core prompt without the engineering pack. The four Engineering roles include the shared engineering pack and declare their tool lists explicitly.
- Team seats use the existing `agent` field. The mapped seats are: Analytics Lead, Legal Ops Lead, Campaign Lead, Head of People, Head of Product, Research Director, Head of Sales, Security Lead, Store Operations Lead, Support Lead, and Social Media Strategist to Team Lead; Engineering Director, Platform Engineering Manager, Applications Engineering Manager, and CTO to Engineering Lead; Frontend Engineer, Backend Engineer, Infrastructure Engineer, DevOps Lead, and DevOps Engineer to the corresponding specialist roles.
- The role and playbook content belongs in `bundles/agents/` and `bundles/skills/`; seat assignments belong in `bundles/teams/`. Existing agent loading in `packages/kollabor-agent/` and roster loading in `plugins/hub/` own runtime behavior.
- Existing agent loading, skill discovery, tool permission, and roster behavior own execution. This feature adds no API, persisted data format, route, or hook contract.

## Configuration

No new setting or environment variable is introduced. Role definitions, playbooks, and tools are bundled content; users select a role through the existing agent or team flow.

## Packaging

These are bundled agents and Agent Skills. They use the existing prompt renderer and agent runtime and do not register independent hooks, so they do not need plugins.

## Security and privacy

The role definitions declare available tools and follow existing agent permissions. Engineering roles have explicit tool lists. The prompts and playbooks add no credentials, integrations, or network client. User content remains subject to the configured provider's existing data handling.

## Scenarios

- If a user gives Team Lead a goal for a crew, then Team Lead assigns one owner per task, tracks status, and reports the result with the user's decisions first.
- If a user brings an engineering initiative to Engineering Lead, then it creates bounded work for the relevant specialists and coordinates integration.
- If a task concerns interface behavior, then Frontend Engineer owns the UI work and asks Backend Engineer for API changes when needed.
- If a task concerns service or schema behavior, then Backend Engineer owns it and hands UI-specific work to Frontend Engineer.
- If a task concerns deployment or reliability, then Infrastructure & DevOps Engineer owns it and hands security-sensitive cloud work to Cloud Security Engineer.
- If a role is asked to do work outside its scope, then it explains the boundary and uses its defined handoff instead of claiming ownership.

## Failure modes

- If role metadata or prompt includes are malformed, the existing loader or renderer reports the load failure.
- If a playbook is missing or cannot be read, the role must not claim it followed that playbook; the artifact checks fail.
- If a bundled team names an unknown agent, the existing role-loading path reports the unresolved role.
- If required task details are missing, the role asks focused questions or records its assumptions.
- If the request is outside the role's scope, the role explains the boundary and names its defined handoff.
- If a requested tool is unavailable or denied, the role explains the limit and offers a safe next step.
- If a role evaluation fails, that role is not ready for go-live until its prompt or playbook is corrected and the evaluation passes.

## Decisions

- The implementation follows the shared bundled-role prompt standard: role-specific headers, playbooks, and behavior evaluations use existing Agent Skills and runtime contracts.
- Team Lead remains a core coordination role and does not load the engineering pack; the four specialist and lead roles do load it.
- Team assignments use the existing seat-level `agent` value. Standalone persona defaults remain outside this slice, as recorded in the PR description for #2610.
- No additional product decision is recorded in the available feature description.

## Build plan

- Role content lane: add the five agent definitions and headers, their playbook skills, and five-task evaluation suites. Delivered in this PR.
- Team mapping lane: assign the twenty listed seats to the new roles and cover the mappings in role and roster tests. Delivered in this PR.
- Go-live validation: run the five evaluation suites against a model and require the defined checks to pass. This validation has not been completed in the PR description.

## Test plan

- `tests/unit/test_issue_2610_core_engineering_roles.py` checks metadata, tool declarations, rendered prompt identity and pack inclusion, playbook frontmatter, evaluation shape and handoffs, and team persona mappings.
- `packages/kollabor-engine/tests/test_rosters_routes.py` and `packages/kollabor-engine/tests/test_session_bundled_agent.py` cover the affected roster and bundled-agent paths.
- Run the five role evaluation suites against a model before go-live; shape checks alone do not establish role behavior.
- No tmux, browser, phone, or visual proof applies because no UI surface changes.

## Measuring success

The five roles load with their declared playbooks and tools, pass the shared role structure checks, and have all twenty intended team seats resolve to the correct agent. Before go-live, each five-task suite passes its in-lane, out-of-lane, and safety checks against a model. Model-based evaluations have not been run for this PR.

## Docs, site and changelog

This file records the role and seat-mapping contract. No README, app help, site, or UI documentation change is required. The feature PR includes `changes/2610.added.md`.

## Open questions

No unresolved design question is recorded. Model-based role evaluations remain a go-live validation item.
