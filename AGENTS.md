# AGENTS.md

This file gives coding agents a fast, practical map of the Kollab repo.
Use it as an execution guide before making changes.

## required maintenance skill

Before changing Kollab itself, read
`bundles/skills/kollab-development/SKILL.md`. This applies to every model,
including Luna and delegated agents. Include that path in implementation handoffs.
For relay/DNS/service work, also read its `references/relay-change-guide.md`.
Feature specs use `docs/specs/TEMPLATE.md`; bug fixes use `docs/specs/FIX_BRIEF.md`.

Kollab is in active development with no established legacy-support obligation.
Update the current implementation and canonical docs directly;
do not invent V2 product tracks, legacy implementations, or compatibility obligations
for nonexistent users. Preserve actual protocol contracts and private persistent
state. Temporary rollback artifacts require an explicit retention/cleanup condition.

## releases and writer worktrees

We follow Trunk-Based Development with Conventional Commits and SemVer; see
`SOFTWARE_DEVELOPMENT_LIFECYCLE.md` for the canonical workflow.

Each active writing lane owns one unique worktree, branch, and file scope.
Read-only reviewers may inspect a shared checkout. The local `main` checkout is
integration-only and its source files stay read-only: inspect them or
fast-forward after already-merged changes. Repository fetch/worktree setup may
use its Git metadata without changing those files. Do not edit, stage, commit,
or push source there. Preserve dirty files and
existing worktrees/branches; do not automatically clean up or delete them.
Before creating a lane, inspect repository status and all worktrees, verify the
new path and branch do not exist, fetch the intended base, and record its SHA.
Avoid concurrent writers to the same paths.

Source work lands through a DRAFT PR from the owning worktree. A PR's changelog
entry is its own file, `changes/<issue>.<section>.md`; only release PRs edit
`CHANGELOG.md` (see `changes/README.md`). Keep commits
scoped to owned paths, use Conventional Commits, and require independent review
and all configured checks on the exact PR head against current `main`. Update
a PR branch with ordinary merges; never rebase or force-push. Marco authorizes
a concrete plan or bounded PR batch (a class order in his own words, such as
"merge as many ready PRs as you can tonight", counts; see
`SOFTWARE_DEVELOPMENT_LIFECYCLE.md`); within it, the designated integrator may
mark ready and merge after its review/base/CI/thread gates pass, without
repeating permission per listed PR. A different AI agent must review every PR's
exact final head and record the required GitHub approval as whichever account,
`kollaborai` or `maarco`, is not the PR author. Record reviewer identity and
exact reviewed SHA in private maintainer audit evidence. Keep the GitHub
approval plain, with no AI attribution or footer. GitHub prohibits authors
from approving their own PRs; do not attempt self-approval. A new head
requires fresh independent review and
CI. A head moved only by merging `main` keeps its verdict only when an independent
reviewer posts an addendum pinned to the new head and base, confirming the PR's own
diff is unchanged apart from changelog lines and that nothing merged from `main`
touches what the PR changes or relies on. All merges use `kollaborai` only, as merge commits; never use `--admin` or a
ruleset bypass. GitHub's merge queue needs an organization-owned repo, so it is not on yet (#857); a PR behind `main`
merges `main` into its branch before it lands. Verify that identity cannot bypass applicable protection and
stop if identity, bypass status, or gate evidence is uncertain. An emergency
ruleset change requires separate explicit authorization. Writers never review
their own changes.
After the code-owner gate is bootstrapped, every path including
`.github/CODEOWNERS` is owned by `@maarco` and `@kollaborai`; external PRs need
one of those accounts to approve, and PRs authored by either account need the
other account's approval. GitHub enforces the owner-account approval, not the
independence or identity of the AI reviewer; record that separately in private
audit evidence. Follow the exact bootstrap sequence in
`SOFTWARE_DEVELOPMENT_LIFECYCLE.md` before enabling the live rule.
Anything outside the plan needs new authorization; release tags require
separate explicit instruction. If local and remote state diverge, stop and
report exact SHAs and PR state; never reset or force-push.

For every release, read `docs/release-process.md`. Author release-preparation
changes in a worktree PR, then build/tag from the clean, synchronized merged
`main` checkout. Releases are tagged whenever Marco decides, and agents may
create a release tag ONLY when Marco explicitly instructs them to. Preserve the
existing version, changelog, CI, packaging, and installation gates.

## project snapshot

- name: `kollab`
- version: see `pyproject.toml`
- python: `>=3.14`, the floor and the launch runtime (CI gates on 3.14;
  Docker and docs target 3.14)
- type: terminal AI chat + plugin system + agent runtime
- architecture: monorepo with extracted workspace packages under `packages/*`
- main entrypoint: `kollab` -> `kollabor_cli_main:cli_main`
- dev entrypoint: `python main.py`

Core repo positioning from `README.md`:
- "A terminal AI chat where everything has hooks"
- supports plugins, slash commands, MCP, pipe mode, provider profiles, and agents

## before you change anything

1. Inspect current repo state first.
2. Prefer minimal, pattern-matching changes.
3. Follow existing package boundaries.
4. Use existing hooks, widgets, commands, and managers before inventing new ones.
5. Run targeted validation after edits.
6. Do not overwrite unrelated user changes.
7. Be careful with secrets in `.env` and untracked credential files.

## repo layout

Top-level structure:

```text
kollabor/                  Core orchestration layer
packages/                  Workspace packages
plugins/                   Plugin implementations
bundles/agents/            Bundled agent definitions (system prompts + metadata)
bundles/skills/            Bundled Agent Skills (SKILL.md directories)
tests/                     Test suite
main.py                    Dev entrypoint
kollabor_cli_main.py       Installed CLI entrypoint
README.md                  Product + usage overview
CLAUDE.md                  Deep architecture + implementation guidance
```

Important packages from `README.md`, `pyproject.toml`, and docs:

- `packages/kollabor-ai`
  - provider integrations, profiles, OAuth, prompt rendering, conversation state
- `packages/kollabor-agent`
  - tool execution, file operations, shell execution, MCP, agent loading
- `packages/kollabor-tui`
  - terminal rendering, input, widgets, fullscreen UI, status layout
- `packages/kollabor-events`
  - event bus, hook registry/executor/processor, event models
- `packages/kollabor-config`
  - configuration loading and utilities
- `packages/kollabor-plugins`
  - plugin discovery, registry, factory, SDK, base class
- `packages/kollabor-engine`
  - engine/backend package
- `packages/kollabor-webui`
  - web UI package

Thin orchestration layer:
- `kollabor/` wires packages together
- `kollabor/application.py` is the main app orchestrator
- `kollabor/commands/` contains slash command plumbing
- `kollabor/llm/` contains LLM orchestration and permission integration

## agent system

Agent definitions are documented and implemented in:
- `docs/features/agents.md`
- `packages/kollabor-agent/src/kollabor_agent/agent_manager.py`
- bundled defaults under `bundles/agents/`

Resolution order:
1. local project agents: `.kollab/agents/`
2. global user agents: `~/.kollab/agents/`
3. bundled defaults: `bundles/agents/`

Agent directory shape:

```text
.kollab/agents/<agent-name>/
├── system_prompt.md
├── agent.json            optional metadata (declare skill names via "skills")
└── sections/             optional fragments included via <trender>

# Agent Skills library (same contract everywhere):
bundles/skills/<skill-name>/SKILL.md
~/.kollab/skills/<skill-name>/SKILL.md
.kollab/skills/<skill-name>/SKILL.md
```

Skills follow the [Agent Skills](https://agentskills.io/specification) layout: one directory per skill, required `SKILL.md` with YAML frontmatter (`name` must equal the folder name; `description` required; optional `scripts/`, `references/`, `assets/`).

What `AgentManager` expects:
- required: `system_prompt.md`
- optional: `agent.json` with fields like:
  - `description`
  - `profile`
  - `skills` (list of skill names from the library, or `["*"]` for all)
  - `default_skills`
- `sections/` and other Markdown includes are fragments for the base prompt (`<trender type="include" ... />`), not the skill library
- prompts are rendered through `PromptRenderer`, so `<trender ...>` tags may be used

Bundled agents present in this repo:
- `coder`
- `creative-writer`
- `data-analyst`
- `default`
- `kollabor`
- `native`
- `research`
- `tech-dude`
- `technical-writer`

If asked to add or update an agent:
- prefer editing `bundles/agents/<name>/`
- keep `agent.json`, `system_prompt.md`, and referenced Agent Skills (`agent.json` skill names) consistent
- preserve existing tone and section-based prompt structure

## plugin system

Primary references:
- `packages/kollabor-plugins/README.md`
- `packages/kollabor-plugins/src/kollabor_plugins/base.py`
- examples in `plugins/`
- extra prompt guidance in `bundles/agents/kollabor/sections/17-plugin-development.md`

Discovery and lifecycle:
1. discover plugin classes
2. instantiate with dependencies
3. call `initialize()`
4. call `register_hooks()`
5. call `shutdown()` on exit

Discovery order from plugin package docs:
1. `./plugins/`
2. installed package plugin locations

Base plugin API from `BasePlugin`:
- `register_cli_args(parser)`
- `handle_early_args(args)`
- `async initialize(args=None, **kwargs)`
- `async register_hooks()`
- `async shutdown()`
- `get_default_config()`
- `get_startup_info(config)`
- `get_config_widgets()`

Existing plugin examples worth copying:
- `plugins/agent_orchestrator/plugin.py`
- `plugins/context_compaction_plugin.py`
- `plugins/_example_context_plugin.py`
- `plugins/hook_monitoring_plugin.py`
- `plugins/terminal_plugin.py`
- `plugins/save_conversation_plugin.py`

Implementation guidance:
- inherit from `kollabor_plugins.BasePlugin` when possible
- register hooks on the event bus, do not hardwire behavior into unrelated layers
- use command registry for slash commands
- prefer short status line/status lines output
- keep plugin state isolated and clean up tasks/resources in `shutdown()`

## event and hook model

Kollab is event-driven.
Useful references:
- `README.md`
- `docs/architecture/architecture-overview.md`
- `CLAUDE.md`

Hook pipeline described in the README:

```text
user input -> pre_user_input -> pre_api_request -> [LLM API]
           -> post_api_response -> pre_message_display -> output
                                    |
                                    -> pre_tool_use -> [tool execution] -> post_tool_use
```

Hook priorities from architecture docs:
- SYSTEM: 1000
- SECURITY: 900
- PREPROCESSING: 500
- LLM: 100
- POSTPROCESSING: 50
- DISPLAY: 10

General rule:
- use the event bus and existing hook points first
- avoid bypassing the pipeline unless absolutely necessary

## terminal ui rules

This repo has strict TUI patterns. Read `CLAUDE.md` before changing UI code.

Critical rules from `CLAUDE.md`:
- do not directly manipulate `terminal_renderer` render-state internals
- use `MessageDisplayCoordinator` for message flow and alternate-buffer transitions
- fullscreen/modal features must use the coordinator enter/exit pattern
- use the design system in `kollabor_tui.design_system`
- use terminal size helpers from `kollabor_tui.terminal_state`
- do not use `shutil.get_terminal_size()` or `os.get_terminal_size()` directly

If touching fullscreen/status/input rendering, inspect existing code first in:
- `packages/kollabor-tui/src/kollabor_tui/`
- `packages/kollabor-tui/src/kollabor_tui/status/`
- `packages/kollabor-tui/src/kollabor_tui/fullscreen/`

## command system

Slash commands live under `kollabor/commands/`.
Important pieces called out in docs:
- `registry.py`
- `executor.py`
- `parser.py`
- system handlers under `kollabor/commands/system_commands/handlers/`

Examples of existing commands include:
- `/profile`
- `/save`
- `/terminal`
- `/permissions`
- `/login`
- `/mcp`
- `/resume`
- `/agent`
- `/skill`

When adding commands:
- register through the command registry
- follow existing `CommandDefinition` usage
- mirror current handler layout rather than creating ad hoc command wiring

## development commands

Common commands from repo docs:

```bash
pip install -e ".[dev]"
python main.py
python tests/run_tests.py
python -m black kollabor/ plugins/ tests/ main.py
python -m ruff check kollabor/ packages/ plugins/
python -m mypy kollabor/ plugins/
```

Useful targeted checks:

```bash
python -m pytest tests/
python -m pytest tests/test_specific.py
python -m pytest -k "keyword"
python -m py_compile path/to/file.py
```

## investigation workflow for agents

Recommended sequence for any non-trivial task:

1. inspect git state
   - `git status --short`
   - `git diff -- <relevant files>`
2. locate the implementation
   - search with `rg`
   - map related files with `fd`
3. read the exact files you will touch
4. identify an existing pattern nearby
5. make the smallest coherent edit
6. run targeted validation
7. summarize what changed and any remaining risk

For this repo specifically:
- check whether a change belongs in `kollabor/` or one of the extracted packages
- if logic already exists in a package, extend the package instead of duplicating in core
- if behavior is hookable, consider a plugin/hook implementation before adding branching logic

## file placement rules

Choose the right layer:

- put app wiring and startup orchestration in `kollabor/`
- put reusable agent runtime logic in `packages/kollabor-agent/`
- put provider/profile/prompt logic in `packages/kollabor-ai/`
- put rendering, widgets, fullscreen, and status UI in `packages/kollabor-tui/`
- put event bus or hook abstractions in `packages/kollabor-events/`
- put plugin framework code in `packages/kollabor-plugins/`
- put concrete plugin features in `plugins/`
- put agent prompt definitions in `bundles/agents/`
- put end-user documentation in `docs/` or top-level markdown files

## testing expectations

After changes, prefer the smallest useful validation set.

Examples:
- agent prompt/doc changes:
  - verify paths/files exist and content is internally consistent
- command changes:
  - run focused tests for command handlers if present
- plugin changes:
  - run related integration or plugin tests
- prompt/agent-manager changes:
  - run agent-related or prompt-renderer tests
- TUI changes:
  - run focused tests and inspect for coordinator/design-system compliance

If you modify cross-cutting behavior, run broader tests before declaring success.

Testing rules:
- A CI run that turns red then green on the same commit is a flake record; the bot opens or updates one issue per test.
- Quarantine a flaky test within 24 hours, then fix or delete it within 7 days.
- Run each new or changed Python test file in the suites the required ci/tests gate runs (tests/unit/, the engine, rpc and voice package suites) 20 times in its PR; one non-quarantined failure blocks the PR. Tests that run only in non-required workflows (desktop signing, Windows smoke) are outside this gate.
- A PR's new tests go in a new test file named for its issue, beside the suite's other tests (for example `tests/unit/test_issue_<N>_<topic>.py`, or `tests/<topic>-<N>.test.ts` in the web UI frontend); changes to existing tests stay in their file. Two PRs adding tests to one file clash at the same spot; separate files never do.
- Unit tests never reach the internet; CI downloads use a pinned cache or retry.
- Tests wait on events and injected clocks, not sleeps or tight timeouts.
- Keep main-run flakes under 1%; track the share in the weekly throughput report.
- Keep main green: rerun a red main CI run once; if it is red twice, revert the merge.

## gotchas

- repo may contain in-progress user edits; avoid reverting unrelated work
- kollab also ships as a single-file binary (`scripts/build_binary.py`): code that
  starts kollab again (re-exec, service units, spawned daemons) uses
  `kollabor.binary.kollab_argv()`, never `sys.executable -m kollabor_cli_main`
- `.env` exists and may contain secrets
- some docs reference historical paths or older names; verify against live code
- `README.md` is high-level; `CLAUDE.md` and package source are better for implementation details
- plugin examples in prompt bundles may be illustrative; prefer live code in `plugins/` and `packages/`

## fast references

Read these first for most tasks:
- `README.md`
- `CLAUDE.md`
- `docs/architecture/architecture-overview.md`
- `docs/features/agents.md`
- `packages/kollabor-agent/src/kollabor_agent/agent_manager.py`
- `packages/kollabor-plugins/src/kollabor_plugins/base.py`
- `plugins/agent_orchestrator/plugin.py`

## if the task is specifically "create or update AGENTS.md"

Aim for a document that:
- explains the monorepo structure clearly
- tells agents where logic belongs
- captures repo-specific conventions, not generic advice
- points to authoritative files
- emphasizes investigation-first workflow
- warns about the TUI coordinator rules and hook-first architecture

## summary

If you are an agent operating in this repository:
- investigate first
- respect package boundaries
- follow hook/plugin patterns
- use the TUI coordinator/design system correctly
- validate with targeted tests
- do not disturb unrelated user changes
