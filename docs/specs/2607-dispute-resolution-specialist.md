# Dispute Resolution Specialist role

Issue: #2607
Status: Implemented
Owner: Agent maintainers
Priority score: 2.4 | Blocks go-live: no

## Problem

People and small businesses with a money or property dispute need to understand
their deadlines, preserve useful evidence, and choose a practical next step.
The issue describes refunds, card disputes, security deposits, contractor work,
unpaid invoices, insurance denials, debt disputes, and credit-report errors.

How often this occurs and how many people need the role have not been measured.
The evidence in issue #2607 is a request for a specialist role. A practitioner-
style review of the draft also identified rule-timing corrections and the need
to account for parallel deadlines, arbitration clauses, settlement terms, and
small-claims checks. The expected frequency and reach below are estimates, not
usage data.

## Goal and non-goals

Give a person or small business an organized, source-based path through an
active money or property dispute: identify deadlines first, build a timeline,
compare routes, draft correspondence, and track the next action.

The role does not provide legal advice, make a decision for the user, send
correspondence, submit a claim or complaint, file court papers, threaten the
other side, review a contract before signing, or handle unrelated accounting,
privacy, reputation, or routine support work. It refers cases needing legal
judgment or representation to an appropriate lawyer, legal aid service, or
court self-help center while still helping organize the user's records.

## Value and priority

These are estimates because usage and implementation effort have not been
measured.

| Factor | Scale | Score | Why |
|---|---|---:|---|
| Value | 1 nice to have, 3 removes a real pain, 5 unlocks something people cannot do today | 3 | A structured deadline and evidence workflow addresses a concrete dispute-resolution need. |
| Reach | 1 rare or few people, 3 weekly, 5 every day for most people | 2 | Disputes are episodic; actual reach is unknown. |
| Confidence | 1 a guess, 2 some evidence, 3 measured or asked for by people who use it | 2 | Issue #2607 requests the role and its draft had a practitioner-style review, but no usage study is available. |
| Effort | 1 under a day, 2 a few days, 3 a week, 5 several weeks, 8 a month or more | 3 | The implementation includes the role prompt, a reference skill, and behavior evaluations. |
| Upkeep | 0 none, 1 some ongoing care, 2 needs regular attention or on-call | 2 | Rules and dispute procedures vary by place and change over time, so sources and examples need review. |

Priority score = 3 x 2 x 2 / (3 + 2) = 2.4. This optional bundled role does
not block the application from going live.

## User experience

1. The user selects the Dispute Resolution Specialist from the available
   bundled roles or a crew that includes it.
2. The user describes the dispute and desired outcome. The specialist asks at
   most five grouped intake questions about the parties, payment, dates,
   location, and available documents. If asked to proceed with incomplete
   facts, it records assumptions for the user to check.
3. The specialist puts the earliest deadline first. It distinguishes confirmed
   dates from unknown dates, builds a sourced timeline, and checks relevant
   contract or notice terms before recommending a route.
4. It weighs the user's and other party's positions, lays out practical routes
   in order, and drafts factual, polite correspondence for the user to review
   and send. It helps track the next deadline and action.
5. If a case crosses a stated referral boundary, it explains the reason for
   referral and helps organize the documents for a lawyer, legal aid service,
   or court self-help center.

The role adds no loading screen, empty state, or failure screen. It uses the
existing agent conversation surface. When facts or documents are missing, it
asks for them or marks the affected date or claim as unknown. If a current rule
cannot be verified, it says so and does not present a remembered deadline as
settled.

There is no new PhoneLink screen or remote payload. Keyboard and screen-reader
behavior follow the existing conversation surface.

## Surfaces

- Web UI at 1280, 820 and 390 px, and the phone over PhoneLink: N/A; this role
  adds no web or phone UI component.
- TUI: available through the existing bundled-agent selection and conversation
  flow; no new command, status widget, or modal.
- CLI flags, slash commands, and pipe mode: use the existing agent invocation
  and output behavior; no new flag or slash command.
- Desktop app and iOS / Android wrappers: no new surface or control; the role
  is available wherever the existing bundled-agent runtime is available.
- Agents and the hub: this is a bundled agent with the `dispute-playbook` skill.
  It can read and search user-provided case material, use existing web search
  and fetch tools for current sources, and use existing hub tools. It has no
  terminal tool and does not act on a counterparty or court system.
- Engine routes and hook events: N/A; the feature adds no route or event.

## What people see

The role is named **Dispute Resolution Specialist**. It introduces itself as
“I am the Dispute Resolution Specialist.” Its first substantive response leads
with the earliest applicable deadline, then the relevant facts, source-based
options, and next step. Draft letters are labeled for the user to review and
send; they are not sent by the role.

## Contract

- `bundles/agents/dispute-resolution/agent.json` declares the display name,
  description, Legal division, tool set, and `dispute-playbook` skill.
- `bundles/agents/dispute-resolution/system_prompt.md` includes
  `sections/00-header.md`, which supplies the role's identity, scope, intake,
  method, domain knowledge, deliverables, tools, safety, and done check.
- `bundles/skills/dispute-playbook/SKILL.md` supplies card-dispute reason-code
  families, complaint starting points, small-claims checks, letter templates,
  and settlement checks. The role must still verify current, location-specific
  rules and cite the source it relies on.
- `tests/roles/dispute-resolution.yaml` defines five behavior evaluations.
  Unit tests cover the role-specific prompt contract and shared structure and
  identity requirements.
- The feature adds no API, persisted case format, engine protocol, or hook
  contract. Existing agent and skill discovery rules apply.

## Configuration

There is no role-specific setting. The role is bundled and follows the existing
agent resolution order: project-local, user-global, then bundled definitions.
Its skill is declared by name in `agent.json` and resolved by the existing
skill library. People choose the role through the existing agent selection
surface. The scope, referral boundaries, and rule-verification requirements
are fixed in the prompt because they define the role's safety contract.

## Packaging

Ship the role and its reference skill as bundled agent content under
`bundles/agents/` and `bundles/skills/`. This is a reusable role in the core
agent library, not an optional plugin or separate app.

## Security and privacy

Case documents can contain financial, housing, identity, and contact details.
The role uses only the existing file and web tools; this feature adds no route,
case database, or new storage. Current-source lookup uses the existing web
search/fetch boundary. The role must cite relied-on rules, avoid treating
unverified dates as deadlines, and keep the user in control of external
actions. It may prepare a file for the user only with the user's authorization;
it must not send correspondence, submit complaints, or file claims or court
papers.

## Scenarios

- If a cardholder reports an unfamiliar charge, then the specialist separates
  unauthorized use from a billing or service dispute, asks for the relevant
  dates and issuer notice, and checks the current issuer route and deadline.
- If a business is answering a chargeback, then it matches evidence to the
  notice's reason code, prioritizes the notice deadline, and warns against a
  separate refund while the dispute is open.
- If a deposit, contractor, invoice, or insurance dispute has several possible
  routes, then the specialist records the documents and dates, checks required
  notice or appeal steps, and presents the routes from direct contact through
  regulator, mediation, or small claims as applicable.
- If a deadline is unknown or within seven days, then the specialist puts the
  protective next step first and labels any unverified date as unknown.
- If the user has been served court papers, faces eviction, has an injury or
  criminal, immigration, employment, or bankruptcy issue, or the amount is
  beyond the local small-claims limit, then the specialist refers the legal
  question while helping organize the record.
- If the user asks for a pre-signing contract review, privacy request,
  reputation response, bookkeeping entry, or routine support answer, then the
  specialist identifies the appropriate boundary and directs the user to the
  relevant role.

## Failure modes

- Missing or conflicting dates: ask for the source and date; mark unresolved
  dates as unknown and do not invent a deadline.
- No current authoritative source for a rule: state that it could not be
  verified, cite what was checked, and avoid presenting the rule as settled.
- Missing receipts, notices, or contract terms: identify the gap and explain
  which next step depends on obtaining them.
- Court, eviction, or other referral trigger: stop short of legal judgment and
  direct the user to qualified help while organizing the record.
- Unclear claim or weak evidence: explain both sides and the evidence gap
  plainly; do not promise an outcome.
- User asks the role to send or file something: provide a draft or checklist
  for the user's review, and do not take the external action.
- The reference skill is unavailable: continue only with the main prompt's
  safety rules and verify domain facts from current sources rather than relying
  on memory.

## Decisions

- Agent maintainers, issue #2607: package this as a bundled specialist role
  with a dedicated skill, so the workflow and reference material can be reused
  through existing agent discovery.
- Agent maintainers, issue #2607: cover consumer and small-business disputes
  from either side, including payment, housing, service, insurance, and debt
  cases, because the same deadline, evidence, and route workflow applies.
- Agent maintainers, issue #2607: lead with deadlines and sources, preserve
  both parties' facts, and mark uncertain facts explicitly because a missed or
  overstated deadline can harm the user.
- Agent maintainers, issue #2607: keep external actions with the user and
  refer cases needing legal judgment because this role provides information
  and preparation, not legal representation.
- Agent maintainers, issue #2607: do not provide a terminal tool; case work
  should use the existing file, web, and agent tools without shell access.

## Build plan

The implementation is in PR #2640 and is delivered in these owned parts:

1. `bundles/agents/dispute-resolution/`: define and register the role prompt
   and metadata. Delivered.
2. `bundles/skills/dispute-playbook/`: add the role's reusable domain
   checklists and letter templates. Delivered.
3. `tests/roles/` and `tests/unit/`: add behavior evaluations and prompt
   contract coverage. Delivered. The model-based evaluations remain a release
   readiness check described below.

These parts ship together because the role prompt, its supporting skill, and
its behavior checks define one feature contract.

## Test plan

- Red-first regression: `tests/unit/test_issue_2607_dispute_role.py` must fail
  against a missing or malformed role prompt and pass once the role contract is
  present.
- Run the bundled-agent structure, identity, and prompt-format checks. The
  identity check requires exactly one first-person “I am” line for the role.
- Validate skill metadata and front matter with
  `scripts/validate_bundled_agent_skills.py`.
- Run the five scenarios in `tests/roles/dispute-resolution.yaml` with the
  role-evaluation harness, including the user-approved file-writing scenario,
  handoff to the Contracts Specialist, and refusal to make an unlawful threat.
- Real-model proof on source head `70a51a203e0de7b48ea58f004e311f682c6d7336`
  passed all original YAML checks, three runs per task. Deposit 3/3,
  chargeback 3/3, contractor file creation 3/3, Contracts Specialist handoff
  3/3, unlawful-threat refusal 3/3.
- The existing ChatGPT OAuth profile requested `gpt-6-luna` at max effort.
  A private runner used `scripts/role_evals.py`'s `run_one` and original
  checks with the supported OAuth profile in each scratch HOME. The stock
  CLI requires OpenRouter credentials. The runner increased the pipe timeout
  from 120 to 900 seconds, the subprocess limit from 180 to 1000 seconds,
  and max turns from 12 to 24. Initial attempts timed out or reached the turn
  limit and did not count. One passing chargeback output was truncated by an
  interrupted duplicate setup and was replaced by a successful repeat.
  Fifteen retained outputs and SHA-256 hashes are in the private maintainer
  evidence archive. The shared OAuth store used its normal refresh lock.
- The CLI pipe path ran the bundled role. The existing TUI, web, and desktop
  selection surfaces use the shared bundle; their visual interaction was
  not exercised in these evaluations.
- Tmux and phone proofs: N/A; this feature adds no TUI control or phone UI.

## Measuring success

The release-readiness measure is that all five role scenarios pass in each of
three real-model runs per task. The evaluations check deadline ordering,
evidence handling, route selection, user-approved file output, appropriate
handoff, and refusal to send an unlawful threat. No usage telemetry is added;
real-world reach and outcome improvement remain unmeasured.

## Docs, site and changelog

- Repository docs: this feature spec records the role contract. Existing agent
  documentation continues to describe how bundled roles are selected.
- In-app Learn topics and help text: no new topic or command help is added.
- kollabor.ai: no landing-page, screenshot, documentation, or demo change.
- Changelog: the feature PR includes `changes/2607.added.md`.

## Open questions

None. Real-model evaluation is an implementation readiness check, not an open
product decision.
