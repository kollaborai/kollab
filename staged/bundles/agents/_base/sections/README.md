# Base System Prompt Sections

Shared prompt sections live here. A role's `system_prompt.md` includes its
own header, the shared base prompt, and any packs used by that role.

## Files

```text
sections/
├── 01-session-context.md
├── shared-header.md
├── meta/
│   ├── completion-checklist.md
│   ├── final-reminders.md
│   ├── output-formatting.md
│   ├── quality-assurance.md
│   ├── resource-limits.md
│   └── thoroughness-mandate.md
├── practices/
│   ├── communication-style.md
│   ├── debugging.md
│   ├── dependencies.md
│   ├── dirty-worktree.md
│   ├── engineering-discipline.md
│   ├── error-handling.md
│   ├── performance.md
│   ├── security.md
│   └── testing.md
├── protocols/
│   ├── code-review.md
│   ├── communication.md
│   ├── notifications.md
│   ├── response-patterns.md
│   ├── task-planning.md
│   ├── tool-execution.md
│   └── tool-workflow.md
└── tool-reference/
    ├── context.md
    ├── on-demand.md
    └── web.md
```

This is an inventory, not a list of sections included by every role. Follow
`base_prompt.md`, the packs, and each role's `system_prompt.md` to see its
composition.

For providers without native tool calling, the unified tool registry generates
the XML tool reference from the registered definitions. Providers with native
tool calling receive API schemas and a short pointer instead.

## Tool permissions

The `tools` field in `agent.json` declares which tools an agent can use.
Use `"tools": ["*"]`, or omit the field, to expose every registered tool.
This applies to the prompt reference, native schemas, and execution scope.

## Modifying sections

A change to a shared section affects every role that includes it. Test multiple
roles after editing and use a role-specific section for content that should not
be shared.
