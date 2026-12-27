// @vitest-environment jsdom
import { readFileSync } from "node:fs";
import path from "node:path";
import { renderToStaticMarkup } from "react-dom/server";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { humanizeToolName, summarizeToolCall } from "../src/utils/tool-summary";
import { conciseStepLabel, toolGroupVariants } from "../src/components/assistant-ui/tool-group";
import { reasoningVariants } from "../src/components/assistant-ui/reasoning";
import { ToolFallback } from "../src/components/assistant-ui/tool-fallback";
import { defaultComponents } from "../src/components/assistant-ui/markdown-text";
import { PermissionPrompt } from "../src/components/PermissionTool";
import { matchSlashCommand, searchCommandItems } from "../src/components/assistant-ui/composer-palette";
import {
  AssistantActivityIndicator,
  hasActiveActivityPart,
  resolveSessionSkills,
} from "../src/components/assistant-ui/thread";
import type { Unstable_TriggerItem } from "@assistant-ui/core";

const sourceRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../src");
const readSource = (file: string) => readFileSync(path.join(sourceRoot, file), "utf8");
const threadSource = readSource("components/assistant-ui/thread.tsx");
const toolGroupSource = readSource("components/assistant-ui/tool-group.tsx");
const reasoningSource = readSource("components/assistant-ui/reasoning.tsx");
const stylesSource = readSource("styles.css");

describe("chat UI polish", () => {
  it("humanizes common shell and file tool variants cleanly", () => {
    expect(humanizeToolName("read_file")).toBe("Read File");
    expect(humanizeToolName("write_file")).toBe("Write File");
    expect(humanizeToolName("edit_file")).toBe("Edit File");
    expect(humanizeToolName("run_shell")).toBe("Run Command");
    expect(humanizeToolName("bash")).toBe("Run Command");
    expect(humanizeToolName("terminal_read")).toBe("Run Command");
    expect(summarizeToolCall("run_shell", JSON.stringify({ command: "ls -la" }))).toBe("List Files");
    expect(summarizeToolCall("run_shell", JSON.stringify({ command: "pwd" }))).toBe("Show Directory");
    expect(summarizeToolCall("run_shell", JSON.stringify({ command: "git fetch origin" }))).toBe("Git Fetch");
    expect(summarizeToolCall("run_shell", JSON.stringify({ command: "cd /repo && git status && git diff" }))).toBe(
      "Git Status · 3 steps",
    );
    expect(summarizeToolCall("run_shell", JSON.stringify({ command: "cd /tmp" }))).toBe("Change Directory");
    expect(summarizeToolCall("edit_file", JSON.stringify({ path: "src/components/assistant-ui/thread.tsx" }))).toBe(
      "Edit File · thread.tsx",
    );
  });

  it("extracts concise labels and keeps expanded tool and reasoning cards aligned with one active indicator", () => {
    expect(conciseStepLabel("run_shell", JSON.stringify({ command: "ls -la" }))).toBe("List Files");
    expect(conciseStepLabel("run_shell", JSON.stringify({ command: "pwd" }))).toBe("Show Directory");
    expect(conciseStepLabel("shell", JSON.stringify({ command: "npm run typecheck" }))).toBe("npm run typecheck");
    expect(conciseStepLabel("edit_file", JSON.stringify({ path: "src/thread.tsx" }))).toBe("Edit File");
    expect(
      conciseStepLabel("edit_file", JSON.stringify({ path: "src/thread.tsx" }), {
        metadata: { acp: { title: "Update thread layout" } },
      }),
    ).toBe("Update thread layout");
    expect(
      conciseStepLabel("mcp__kollab-hub__hub_msg", "{}", {
        metadata: { acp: { title: "mcp__kollab-hub__hub_msg" } },
      }),
    ).toBe("Hub Message");

    for (const classes of [toolGroupVariants({ variant: "ghost" }), reasoningVariants({ variant: "ghost" })]) {
      expect(classes).toContain("data-open:-mx-2.5");
      expect(classes).toContain("data-open:w-[calc(100%+1.25rem)]");
    }
    expect(toolGroupSource).toContain("aui-tool-group-trigger");
    expect(toolGroupSource).toContain('data-slot="tool-group-trigger"');
    expect(toolGroupSource).toContain(
      "group-data-[variant=ghost]/tool-group-root:group-data-open/tool-group-root:ms-0",
    );
    expect(toolGroupSource).toContain(
      "group-data-[variant=ghost]/tool-group-root:group-data-open/tool-group-root:w-full",
    );
    expect(reasoningSource).toContain("aui-reasoning-trigger");
    expect(reasoningSource).toContain('data-slot="reasoning-content"');
    expect(reasoningSource).toContain(
      "group-data-[variant=ghost]/reasoning-root:group-data-open/reasoning-root:ms-0",
    );
    expect(reasoningSource).toContain(
      "group-data-[variant=ghost]/reasoning-root:group-data-open/reasoning-root:w-full",
    );

    expect(threadSource).toContain('data-has-active-activity={hasActiveActivity ? "true" : undefined}');
    expect(threadSource).toContain('(part.type === "tool-call" &&');
    expect(threadSource).toContain('(part.type === "reasoning" && part.status?.type === "running")');
    expect(stylesSource).toContain('[data-has-active-activity="true"] .aui-md[data-status="running"]');
    expect(stylesSource).toContain("--kollab-stream-dot: none;");
    expect(stylesSource).toMatch(
      /@media \(prefers-reduced-motion: no-preference\)[\s\S]*animation: kollab-stream-pulse/,
    );
  });

  it("renders no trailing status while a tool or reasoning part is active", () => {
    expect(
      hasActiveActivityPart([{ type: "tool-call", status: { type: "running" } }]),
    ).toBe(true);
    expect(
      hasActiveActivityPart([{ type: "reasoning", status: { type: "running" } }]),
    ).toBe(true);
    expect(
      hasActiveActivityPart([{ type: "tool-call", status: { type: "complete" }, result: "done" }]),
    ).toBe(false);

    expect(
      renderToStaticMarkup(<AssistantActivityIndicator hasActiveActivityPart />),
    ).toBe("");
    const idleMarkup = renderToStaticMarkup(
      <AssistantActivityIndicator hasActiveActivityPart={false} />,
    );
    expect(idleMarkup).toContain('role="status"');
    expect(idleMarkup).toContain('aria-label="Assistant is working"');
  });

  it("falls back to summarizeToolCall on ACP diff cards without an explicit title and uses highlight/destructive diff colors", () => {
    const markup = renderToStaticMarkup(
      <ToolFallback
        type="tool-call"
        toolCallId="tc-diff-1"
        toolName="edit_file"
        args={{ path: "src/components/assistant-ui/markdown-text.tsx" }}
        argsText={JSON.stringify({ path: "src/components/assistant-ui/markdown-text.tsx" })}
        result={{
          metadata: {
            acp: {
              content: [
                {
                  type: "diff",
                  path: "src/components/assistant-ui/markdown-text.tsx",
                  oldText: "old line",
                  newText: "new line",
                },
              ],
            },
          },
        }}
        status={{ type: "complete" }}
        addResult={() => {}}
        resume={() => {}}
      />,
    );

    expect(markup).toContain("Edit File · markdown-text.tsx");
    expect(markup).not.toContain(">Tool<");
    expect(markup).not.toContain("emerald");
  });

  it("keeps tables keyboard-scrollable and honors reduced-motion preferences", () => {
    const Table = defaultComponents.table!;
    const markup = renderToStaticMarkup(
      <Table>
        <tbody>
          <tr>
            <td>Cell</td>
          </tr>
        </tbody>
      </Table>,
    );

    expect(markup).toContain('role="region"');
    expect(markup).toContain('aria-label="Table"');
    expect(markup).toContain('tabindex="0"');
    expect(markup).toContain("overflow-x-auto");
    expect(stylesSource).toMatch(
      /@media \(prefers-reduced-motion: reduce\)\s*\{\s*\.animate-in,\s*\.animate-out\s*\{\s*animation-duration:\s*0\.01ms !important;/,
    );
  });

  it("renders permission prompt cards left-aligned with light and dark surface contrast", () => {
    const markup = renderToStaticMarkup(
      <PermissionPrompt
        type="tool-call"
        toolCallId="perm-ui-1"
        toolName="request_permission"
        args={{
          tool_name: "run_shell",
          risk_level: "medium",
          risk_reason: "Runs the build",
          input: { command: "npm run build" },
        }}
        argsText="{}"
        status={{ type: "complete" }}
        addResult={() => {}}
        resume={() => {}}
      />,
    );

    expect(markup).toContain("text-left");
    expect(markup).toContain("bg-muted");
    expect(markup).toContain("dark:bg-card");
    expect(markup).toContain("wrap-anywhere");
    expect(markup).toContain("Permission required: Run · npm run build");
  });

  it("formats resolved permission scopes without raw snake_case", () => {
    const markup = renderToStaticMarkup(
      <PermissionPrompt
        type="tool-call"
        toolCallId="perm-ui-2"
        toolName="request_permission"
        args={{ tool_name: "edit_file", tool_type: "file_edit", risk_level: "low" }}
        argsText="{}"
        result={{ decision: "approve", scope: "always_edits" }}
        status={{ type: "complete" }}
        addResult={() => {}}
        resume={() => {}}
      />,
    );

    expect(markup).toContain("Allowed (always edits)");
    expect(markup).toContain("Edit File");
    expect(markup).not.toContain("always_edits");
    expect(markup).not.toContain("file_edit");
  });

  it("keeps the slash palette open across spaces for subcommands and skill arguments while closing for free-form args", () => {
    const items: Unstable_TriggerItem[] = [
      { id: "hub", type: "command", label: "Hub", metadata: { depth: 0, aliases: ["mesh"] } },
      { id: "hub::status::0", type: "command", label: "status", metadata: { depth: 1, parentId: "hub" } },
      { id: "hub::tasks::1", type: "command", label: "tasks", metadata: { depth: 1, parentId: "hub", args: "list|mine|cancel" } },
      { id: "hub::tasks::choice::list", type: "command", label: "list", metadata: { depth: 2, parentId: "hub", subcommand: "tasks" } },
      { id: "hub::tasks::choice::mine", type: "command", label: "mine", metadata: { depth: 2, parentId: "hub", subcommand: "tasks" } },
      { id: "skills", type: "command", label: "Skills", metadata: { depth: 0, aliases: ["skill", "sk"] } },
      { id: "skills::load::0", type: "command", label: "load", metadata: { depth: 1, parentId: "skills", strictArgSlot: true } },
      { id: "skills::load::skill::banana-pro", type: "command", label: "banana-pro", description: "Director", metadata: { depth: 2, parentId: "skills", subcommand: "load" } },
      { id: "skills::load::skill::arch-deploy", type: "command", label: "arch-deploy", description: "Deploy", metadata: { depth: 2, parentId: "skills", subcommand: "load" } },
      { id: "cd", type: "command", label: "Cd", metadata: { depth: 0 } },
      { id: "cd::..::0", type: "command", label: "..", metadata: { depth: 1, parentId: "cd" } },
      { id: "clear", type: "command", label: "Clear", metadata: { depth: 0 } },
    ];

    // Typing `/hub ` opens Stage 2 showing hub's subcommands
    expect(matchSlashCommand(items, "/hub ", "/", 5)).toEqual({ query: "hub ", offset: 0, endOffset: 5 });
    expect(searchCommandItems(items, "hub ").map((i) => i.label)).toEqual(["status", "tasks"]);

    // Typing `/hub ta` ranks prefix match ("tasks") before substring match ("status")
    expect(matchSlashCommand(items, "/hub ta", "/", 7)).toEqual({ query: "hub ta", offset: 0, endOffset: 7 });
    expect(searchCommandItems(items, "hub ta").map((i) => i.label)).toEqual(["tasks", "status"]);
    expect(searchCommandItems(items, "hub tas").map((i) => i.label)).toEqual(["tasks"]);

    // Leaf subcommand followed by space closes palette so Enter submits
    expect(matchSlashCommand(items, "/hub status ", "/", 12)).toBeNull();

    // Pipe choices open at Stage 3 (`/hub tasks `)
    expect(matchSlashCommand(items, "/hub tasks ", "/", 11)).toEqual({ query: "hub tasks ", offset: 0, endOffset: 11 });
    expect(searchCommandItems(items, "hub tasks ").map((i) => i.label)).toEqual(["list", "mine"]);

    // Alias `/skill ` drills into load, and `/skill load ba` queries skills live
    expect(matchSlashCommand(items, "/skill ", "/", 7)).toEqual({ query: "skill ", offset: 0, endOffset: 7 });
    expect(searchCommandItems(items, "skill ").map((i) => i.label)).toEqual(["load"]);
    expect(matchSlashCommand(items, "/skill load ", "/", 12)).toEqual({ query: "skill load ", offset: 0, endOffset: 12 });
    expect(searchCommandItems(items, "skill load ").map((i) => i.label)).toEqual(["banana-pro", "arch-deploy"]);
    expect(matchSlashCommand(items, "/skill load ba", "/", 14)).toEqual({ query: "skill load ba", offset: 0, endOffset: 14 });
    expect(searchCommandItems(items, "skill load ba").map((i) => i.label)).toEqual(["banana-pro"]);

    // Typo inside strict skill slot stays open so user sees "No matching skills"
    expect(matchSlashCommand(items, "/skill load zzz", "/", 15)).toEqual({ query: "skill load zzz", offset: 0, endOffset: 15 });
    expect(searchCommandItems(items, "skill load zzz")).toEqual([]);

    // Completed skill + trailing space closes palette so Enter submits
    expect(matchSlashCommand(items, "/skills load banana-pro ", "/", 24)).toBeNull();

    // Free-form `/cd /tmp` closes palette so Enter submits; `/clear ` closes palette; Escape (cursor 0) closes
    expect(matchSlashCommand(items, "/cd /tmp", "/", 8)).toBeNull();
    expect(matchSlashCommand(items, "/clear ", "/", 7)).toBeNull();
    expect(matchSlashCommand(items, "/hub ", "/", 0)).toBeNull();
  });

  it("scopes /skills load and unload completions to the active agent's available and loaded skills", () => {
    const library = [
      { name: "code-review", description: "Bundled code review", layer: "bundled" as const },
      { name: "explore-agent-system", description: "Explore agents", layer: "bundled" as const },
      { name: "repository-coordinator", description: "Coordinate repo", layer: "bundled" as const },
    ];
    const resolved = resolveSessionSkills(
      {
        agent: {
          name: "koordinator",
          available_skills: ["explore-agent-system", "repository-coordinator", "hyperframes", "advisor"],
          active_skills: ["advisor"],
        },
      },
      library,
    );

    // Unassigned bundled skill (code-review) is excluded; discovered agent skills (hyperframes) are included;
    // already-active skill (advisor) moves to unloadable.
    expect(resolved.loadable.map((s) => s.name)).toEqual([
      "explore-agent-system",
      "hyperframes",
      "repository-coordinator",
    ]);
    expect(resolved.loadable.find((s) => s.name === "explore-agent-system")?.description).toBe("Explore agents");
    expect(resolved.unloadable.map((s) => s.name)).toEqual(["advisor"]);

    // Explicit empty available_skills never falls back to leaking unassigned bundled skills.
    const none = resolveSessionSkills({ agent: { name: "minimal", available_skills: [], active_skills: [] } }, library);
    expect(none.loadable).toEqual([]);
    expect(none.unloadable).toEqual([]);

    // Unavailable or incomplete session state must not expose workspace skills.
    const unavailable = resolveSessionSkills(null, library);
    expect(unavailable.loadable).toEqual([]);
    expect(unavailable.unloadable).toEqual([]);

    const missingAllowlist = resolveSessionSkills({ agent: { name: "minimal" } }, library);
    expect(missingAllowlist.loadable).toEqual([]);
    expect(missingAllowlist.unloadable).toEqual([]);
  });
});
