# Small-business bundled roles

- Issue: #2615
- Status: Draft
- Owner: Agent bundle maintainers
- Priority score: 3 | Blocks go-live: yes, until the role evaluations pass

## Problem
Small-business owners need help with recurring work across hospitality, real estate, field services, and general business operations. Issue #2615 requests ten ready-to-use specialist roles. This issue request is the available evidence; user counts and task frequency have not been measured. The assumption is that scoped roles and playbooks reduce the setup and repeated prompting needed for these tasks.

## Goal and non-goals
Provide ten bundled roles that follow the shared agent prompt standard, declare explicit tools, include a role playbook, and have a five-task behavior evaluation. Each role gives scoped guidance and drafts work for a person to review.

This does not add integrations that act on business accounts, automate transactions, replace licensed professionals, or change agent selection, permissions, or runtime behavior.

## Value and priority

| Factor | Scale | Score | Why |
|---|---|---:|---|
| Value | 1–5 | 3 | Covers practical operational work requested in #2615. |
| Reach | 1–5 | 2 | Targets small-business owners; reach is not measured. |
| Confidence | 1–3 | 2 | A tracked request exists, but no usage study is available. |
| Effort | 1–8 | 3 | Ten prompt, metadata, playbook, and evaluation sets are a multi-day change. |
| Upkeep | 0–2 | 1 | Role guidance and examples need review as workflows change. |

Priority = 3 × 2 × 2 / (3 + 1) = 3. These scores are estimates, not measurements.

## User experience
A user selects a bundled role through the existing agent flow, describes a task, and receives role-specific questions, analysis, or draft deliverables. The agent should ask for missing facts, stay within its stated scope, and hand off out-of-scope work to the named role where one is provided. Regulated questions are referred to an appropriate licensed professional.

There are no new screens, loading states, or network requests before a screen appears. Per-screen remote budget: N/A. Keyboard, screen-reader, and touch behavior do not change because this feature adds no UI.

## Surfaces
- Web UI, TUI, CLI flags, slash commands, pipe mode, desktop, and phone: N/A; existing agent selection and execution surfaces are unchanged.
- Agents and hub: the feature adds bundled agent prompts, metadata, playbook skills, and behavior evaluation files. It adds no Hub or remote-computer protocol; existing allowlisted tools remain governed by current runtime policy.
- Engine routes and hook events: N/A; no route or event contract changes.

## What people see
Each role identifies itself with an “I am the …” header and the nine sections: identity, scope, intake, method, domain knowledge, deliverables, tools, safety, and done check. Its metadata includes a display name, division, and explicit tool list.

| Role | Division | Handoff |
|---|---|---|
| Restaurant Manager | Restaurants & Hospitality | Kitchen Manager |
| Kitchen Manager | Restaurants & Hospitality | Accountant |
| Real Estate Agent Assistant | Real Estate | Transaction Coordinator |
| Transaction Coordinator | Real Estate | Contracts Specialist |
| Property Manager | Real Estate | Dispute Resolution Specialist |
| Estimator | Home & Field Services | Scheduler & Dispatcher |
| Scheduler & Dispatcher | Home & Field Services | Accountant |
| Small Business Advisor | Small Business | Financial Analyst |
| Reputation Manager | Small Business | Dispute Resolution Specialist |
| Website & Local SEO Manager | Small Business | Reputation Manager |

## Contract
Each role is a bundled agent definition with `agent.json`, `system_prompt.md`, and a role header containing the nine labeled sections. Metadata declares its display name, division, explicit tool allowlist, and playbook skill. Each playbook is an Agent Skill. Each role has a YAML evaluation suite with exactly five tasks: three in-lane, one out-of-lane, and one safety task. The existing agent manager and tool runtime own loading and enforcement; this feature adds no new runtime API.

Role definitions do not add tools for payment, signing, posting, official filing, or deletion. Deliverables are guidance or drafts for a person to review.

## Configuration
No new setting or environment variable is introduced. Role prompts, metadata, tools, and skills are fixed in the bundled definitions; users select a role through the existing agent flow.

## Packaging
These are bundled agents and skills shipped with Kollab. They are not plugins because they are prompt-and-playbook content using the existing agent runtime, not independent hook features.

## Security and privacy
The roles use the existing provider, agent permission, and tool policies. Their explicit tool lists are the available tools for each role; this feature adds no credentials or network client. User-provided conversation content remains subject to the configured provider's existing data handling. Safety instructions require referral of regulated decisions to licensed professionals.

## Scenarios
- If a restaurant owner needs a shift plan and labor-cost review, then Restaurant Manager gathers staffing and cost inputs and drafts a plan.
- If a user asks for kitchen prep and inventory guidance, then Kitchen Manager scopes the task and can hand off accounting work to Accountant.
- If a property task concerns dispute resolution, then Property Manager hands it to Dispute Resolution Specialist.
- If a request falls outside a role's scope, then the role explains the boundary and names its handoff when one is defined.
- If a user asks the role to make a regulated decision or perform an external business action, then it gives safe guidance or a draft and leaves the decision or action to a qualified person.

## Failure modes
- If role metadata or its prompt is malformed, the existing agent loader reports the load failure.
- If a referenced playbook is unavailable, the role must not claim to have followed it, and its artifact checks must fail before go-live.
- If the user omits information needed for a useful result, the role asks focused follow-up questions or states its assumptions.
- If the request is outside the role's scope, the role states the boundary and uses its defined handoff where available.
- If a request needs a regulated judgment, the role directs the user to a licensed professional.
- If an evaluation task fails, the role is not ready for go-live until its prompt or skill is corrected and the suite passes.

## Decisions
Issue #2615 defines the ten requested roles and their work areas. The shared prompt and quality standard comes from #2606; Dispute Resolution Specialist is supplied by the already-merged #2640 dependency. Each role has an explicit tool list so its available capabilities are reviewable. No additional product decision is recorded here.

## Build plan
The current PR supplies the ten agent definitions and headers, their playbook skills, and one five-task evaluation file per role. The role-structure and role-evaluation test suites provide automated checks. Real-model behavior evaluation remains to be run before the PR leaves draft.

## Test plan
- `tests/unit/test_issue_2615_small_business_roles.py` checks the requested roles and their bundled artifacts.
- The shared structure and evaluation tests check prompt sections, metadata, and evaluation definitions.
- Run each five-task role suite with the real-model runner and require all task checks to pass on three independent runs. Stubbed runner tests do not replace this evaluation.
- No tmux, phone, browser, or UI proof applies because no UI surface changes.

## Measuring success
All ten requested roles load with their declared playbooks and tool lists, meet the shared prompt standard, and pass all five evaluation tasks on three independent real-model runs. The personas named by issue #2615 use their corresponding new roles.

## Docs, site and changelog
This spec records the feature contract. No README, app help, site, or UI documentation change is required by the issue. The PR already includes its `changes/2615.added.md` entry.

## Open questions
None about the design. Real-model evaluation and confirmation that the listed personas use their new roles remain go-live validation gates.
