// @vitest-environment jsdom
import { readFileSync } from "node:fs";
import path from "node:path";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { EngineApi } from "@/api";
import { AGENT_SETTINGS_TABS } from "@/components/panels/AgentSettings";
import { AgentTools } from "@/components/panels/AgentTools";

type Tool = { name: string; description: string; category: string };
type Definition = { name: string; system_prompt: string; description: string | null; tools: string[] | null; skills: string[]; layer: "bundled" | "project" | "global" };
const tools: Tool[] = [
  { name: "file-edit", description: "  \n Edit a file.\nMore detail.", category: "file_ops" },
  { name: "file-read", description: "Read a file", category: "file_ops" },
  { name: "terminal", description: "", category: "terminal" },
];
const definition = (assigned: string[] | null): Definition => ({ name: "coder", system_prompt: "", description: null, tools: assigned, skills: [], layer: "bundled" });

let host: HTMLDivElement;
let root: Root;
let api: {
  listTools: ReturnType<typeof vi.fn>;
  getAgentDefinition: ReturnType<typeof vi.fn>;
  updateAgentDefinition: ReturnType<typeof vi.fn>;
};

async function render(agent = "coder", workspace = "/work", propsApi = api) {
  await act(async () => { root.render(<AgentTools api={propsApi as unknown as EngineApi} agent={agent} workspace={workspace} displayName="Coder" />); });
  await act(async () => {});
}
function button(name: string) {
  return [...host.querySelectorAll<HTMLButtonElement>("button")].find((item) => item.textContent?.includes(name));
}
async function click(name: string) {
  const item = button(name);
  if (!item) throw new Error(`Missing button: ${name}`);
  await act(async () => item.click());
}

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div"); document.body.append(host); root = createRoot(host);
  api = {
    listTools: vi.fn().mockResolvedValue({ tools, count: tools.length }),
    getAgentDefinition: vi.fn().mockResolvedValue(definition(null)),
    updateAgentDefinition: vi.fn().mockResolvedValue(definition(null)),
  };
});
afterEach(async () => { await act(async () => root.unmount()); host.remove(); vi.restoreAllMocks(); });

describe("Agent Settings Tools tab (#2112)", () => {
  it("lists Tools before Skills and hides it without an agent/workspace, falling back to Session", () => {
    expect(AGENT_SETTINGS_TABS.map(({ id }) => id)).toEqual(["appearance", "session", "system-prompt", "agent-type", "tools", "skills", "mcp-servers", "plugins"]);
    const source = readFileSync(path.resolve(process.cwd(), "src/components/panels/PanelHost.tsx"), "utf8");
    expect(source).toMatch(/const hasToolTarget\s*=\s*!!session\.agent\s*&&\s*!!session\.workspace/);
    expect(source).toMatch(/area\.id\s*!==\s*"tools"\s*\|\|\s*hasToolTarget/);
    expect(source).toMatch(/agentTab\s*===\s*"tools"\s*&&\s*!hasToolTarget[\s\S]*?"session"/);
  });

  it.each([null, ["*"], ["*", "extra"]])("shows All Tools for %s", async (assigned) => {
    api.getAgentDefinition.mockResolvedValueOnce(definition(assigned));
    await render();
    expect(button("All Tools")?.getAttribute("aria-pressed")).toBe("true");
    expect(host.textContent).toContain("All available tools are enabled for this agent.");
    expect(host.querySelectorAll("button[aria-pressed]")).toHaveLength(2);
  });

  it("shows canonical selected rows, trimmed first non-empty details, and treats aliases as off", async () => {
    api.getAgentDefinition.mockResolvedValueOnce(definition(["file_read", "mcp", "mcp-tool", "mcp:s:t", "unknown"]));
    await render();
    expect(button("Selected Tools")?.getAttribute("aria-pressed")).toBe("true");
    expect(button("file-edit")?.textContent).toContain("Edit a file.");
    expect(button("file-edit")?.getAttribute("aria-pressed")).toBe("false");
    expect(button("file-read")?.getAttribute("aria-pressed")).toBe("false");
    await click("file-read");
    expect(api.updateAgentDefinition).toHaveBeenLastCalledWith("coder", { tools: ["file_read", "mcp", "mcp-tool", "mcp:s:t", "unknown", "file-read"], scope: "project", workspace: "/work" });
    await click("file-read");
    expect(api.updateAgentDefinition).toHaveBeenLastCalledWith("coder", { tools: ["file_read", "mcp", "mcp-tool", "mcp:s:t", "unknown"], scope: "project", workspace: "/work" });
  });

  it("switches All to Selected with every catalog name and mcp-tool, and All saves wildcard", async () => {
    await render();
    await click("Selected Tools");
    expect(api.updateAgentDefinition).toHaveBeenLastCalledWith("coder", { tools: ["file-edit", "file-read", "terminal", "mcp-tool"], scope: "project", workspace: "/work" });
    await click("All Tools");
    expect(api.updateAgentDefinition).toHaveBeenLastCalledWith("coder", { tools: ["*"], scope: "project", workspace: "/work" });
  });

  it("queues full-list saves in order and ignores a result after the target changes", async () => {
    let finish!: () => void;
    api.updateAgentDefinition.mockImplementationOnce(() => new Promise((resolve) => { finish = () => resolve(definition(["file-edit", "file-read", "mcp-tool"])); }));
    await render();
    await act(async () => { button("Selected Tools")?.click(); button("All Tools")?.click(); });
    expect(api.updateAgentDefinition).toHaveBeenCalledTimes(1);
    expect(api.updateAgentDefinition).toHaveBeenNthCalledWith(1, "coder", { tools: ["file-edit", "file-read", "terminal", "mcp-tool"], scope: "project", workspace: "/work" });
    await render("reviewer", "/elsewhere");
    await act(async () => { finish(); await Promise.resolve(); });
    expect(api.getAgentDefinition).toHaveBeenLastCalledWith("reviewer", "/elsewhere");
  });

  it("shows read errors and empty state, and failed saves re-read only when no later save is queued", async () => {
    api.listTools.mockRejectedValueOnce(new Error("catalog rejected"));
    await render();
    expect(host.querySelector('[role="alert"]')?.textContent).toContain("catalog rejected");
    expect(host.querySelectorAll("button")).toHaveLength(0);

    api = { listTools: vi.fn().mockResolvedValue({ tools: [], count: 0 }), getAgentDefinition: vi.fn().mockResolvedValue(definition([])), updateAgentDefinition: vi.fn() };
    await render("coder", "/work", api);
    await click("Selected Tools");
    expect(host.textContent).toContain("No tools found.");

    api = { listTools: vi.fn().mockResolvedValue({ tools, count: tools.length }), getAgentDefinition: vi.fn().mockResolvedValue(definition(null)), updateAgentDefinition: vi.fn().mockRejectedValueOnce(new Error("save rejected")) };
    await render("coder", "/work", api);
    await click("Selected Tools");
    expect(api.getAgentDefinition).toHaveBeenCalledTimes(2);
    expect(host.querySelector('[role="alert"]')?.textContent).toContain("save rejected");
  });
});
