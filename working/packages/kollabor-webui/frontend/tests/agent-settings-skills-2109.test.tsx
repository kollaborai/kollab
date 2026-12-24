// @vitest-environment jsdom
import { readFileSync } from "node:fs";
import path from "node:path";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { EngineApi } from "@/api";
import { AGENT_SETTINGS_TABS } from "@/components/panels/AgentSettings";
import { AgentSkills } from "@/components/panels/AgentSkills";

type Skill = { name: string; description: string; layer: "bundled" | "project" | "global" };
type Definition = { name: string; system_prompt: string; description: string | null; tools: string[]; skills: string[]; layer: "bundled" | "project" | "global" };

const skillRows: Skill[] = [
  { name: "alpha", description: "Alpha details", layer: "bundled" },
  { name: "tdd", description: "Test driven development", layer: "bundled" },
  { name: "global-skill", description: "User skill", layer: "global" },
  { name: "project-skill", description: "Project skill", layer: "project" },
];
const definition = (skills: string[]): Definition => ({ name: "coder", system_prompt: "", description: null, tools: [], skills, layer: "bundled" });

let host: HTMLDivElement;
let root: Root;
let api: {
  listSkills: ReturnType<typeof vi.fn>;
  getAgentDefinition: ReturnType<typeof vi.fn>;
  updateAgentDefinition: ReturnType<typeof vi.fn>;
};

async function render(agent = "coder", workspace = "/work", propsApi = api) {
  await act(async () => {
    root.render(<AgentSkills api={propsApi as unknown as EngineApi} agent={agent} workspace={workspace} />);
  });
  await act(async () => {});
}

function row(name: string) {
  return [...host.querySelectorAll<HTMLButtonElement>("button")].find((button) => button.textContent?.includes(name));
}

async function click(name: string) {
  const button = row(name);
  if (!button) throw new Error(`Missing skill row: ${name}`);
  await act(async () => button.click());
}

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  api = {
    listSkills: vi.fn().mockResolvedValue({ skills: skillRows, count: skillRows.length }),
    getAgentDefinition: vi.fn().mockResolvedValue(definition(["alpha"])),
    updateAgentDefinition: vi.fn().mockResolvedValue(definition(["alpha"])),
  };
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.restoreAllMocks();
});

describe("Agent Settings Skills tab (#2109)", () => {
  it("lists Skills after Session and filters the tab without an agent or workspace, falling back to Session", async () => {
    expect(AGENT_SETTINGS_TABS.map(({ id }) => id)).toEqual(["appearance", "session", "system-prompt", "agent-type", "tools", "skills", "mcp-servers", "plugins"]);
    const hostSource = readFileSync(path.resolve(process.cwd(), "src/components/panels/PanelHost.tsx"), "utf8");
    expect(hostSource).toMatch(/const hasSkillTarget\s*=\s*!!session\.agent\s*&&\s*!!session\.workspace/);
    expect(hostSource).toMatch(/area\.id\s*!==\s*"skills"\s*\|\|\s*hasSkillTarget/);
    expect(hostSource).toMatch(/agentTab\s*===\s*"skills"\s*&&\s*!hasSkillTarget[\s\S]*?"session"/);
  });

  it("loads library order and definition state, then saves the full explicit list on each click", async () => {
    await render();
    expect(api.listSkills).toHaveBeenCalledWith("/work");
    expect(api.getAgentDefinition).toHaveBeenCalledWith("coder", "/work");
    expect([...host.querySelectorAll("button")].map((button) => button.textContent)).toEqual(skillRows.map(({ name, description }) => `${name}${description}`));
    expect(row("alpha")?.getAttribute("aria-pressed")).toBe("true");
    expect(row("tdd")?.getAttribute("aria-pressed")).toBe("false");
    await click("tdd");
    expect(api.updateAgentDefinition).toHaveBeenLastCalledWith("coder", { skills: ["alpha", "tdd"], scope: "project", workspace: "/work" });
  });

  it("expands exactly [\"*\"] on removal and keeps * when mixed with named skills", async () => {
    api.getAgentDefinition.mockResolvedValueOnce(definition(["*"]));
    await render();
    expect(row("alpha")?.getAttribute("aria-pressed")).toBe("true");
    await click("alpha");
    expect(api.updateAgentDefinition).toHaveBeenLastCalledWith("coder", { skills: ["tdd"], scope: "project", workspace: "/work" });

    api = {
      listSkills: vi.fn().mockResolvedValue({ skills: skillRows, count: skillRows.length }),
      getAgentDefinition: vi.fn().mockResolvedValue(definition(["*", "tdd"])),
      updateAgentDefinition: vi.fn().mockResolvedValue(definition(["*", "tdd"])),
    };
    await render("coder", "/work", api);
    expect(row("alpha")?.getAttribute("aria-pressed")).toBe("false");
    expect(row("tdd")?.getAttribute("aria-pressed")).toBe("true");
    await click("alpha");
    expect(api.updateAgentDefinition).toHaveBeenLastCalledWith("coder", { skills: ["*", "tdd", "alpha"], scope: "project", workspace: "/work" });
  });

  it("preserves unknown names and locks global/project rows as assigned without saving them", async () => {
    api.getAgentDefinition.mockResolvedValueOnce(definition(["alpha", "removed-skill"]));
    await render();
    for (const name of ["global-skill", "project-skill"]) {
      expect(row(name)?.getAttribute("aria-pressed")).toBe("true");
      expect(row(name)?.disabled).toBe(true);
      await click(name);
    }
    await click("tdd");
    expect(api.updateAgentDefinition).toHaveBeenCalledTimes(1);
    expect(api.updateAgentDefinition).toHaveBeenCalledWith("coder", { skills: ["alpha", "removed-skill", "tdd"], scope: "project", workspace: "/work" });
  });

  it("queues two quick clicks in order with each click's complete list", async () => {
    let finishFirst!: () => void;
    api.updateAgentDefinition.mockImplementationOnce(() => new Promise((resolve) => { finishFirst = () => resolve(definition(["alpha", "tdd"])); }));
    await render();
    await act(async () => {
      row("tdd")?.click();
      row("alpha")?.click();
    });
    expect(row("tdd")?.getAttribute("aria-pressed")).toBe("true");
    expect(row("alpha")?.getAttribute("aria-pressed")).toBe("false");
    expect(api.updateAgentDefinition).toHaveBeenCalledTimes(1);
    expect(api.updateAgentDefinition).toHaveBeenNthCalledWith(1, "coder", { skills: ["alpha", "tdd"], scope: "project", workspace: "/work" });
    await act(async () => { finishFirst(); await Promise.resolve(); });
    expect(api.updateAgentDefinition).toHaveBeenNthCalledWith(2, "coder", { skills: ["tdd"], scope: "project", workspace: "/work" });
  });

  it("re-reads after a failed save, reports the error and allows later saves", async () => {
    api.updateAgentDefinition.mockRejectedValueOnce(new Error("save rejected"));
    api.getAgentDefinition.mockResolvedValueOnce(definition(["alpha"])).mockResolvedValueOnce(definition(["tdd"]));
    await render();
    await click("tdd");
    expect(host.querySelector('[role="alert"]')?.textContent).toContain("save rejected");
    expect(api.getAgentDefinition).toHaveBeenCalledTimes(2);
    expect(row("alpha")?.getAttribute("aria-pressed")).toBe("false");
    expect(row("tdd")?.getAttribute("aria-pressed")).toBe("true");
    await click("alpha");
    expect(api.updateAgentDefinition).toHaveBeenCalledTimes(2);
  });

  it("shows a read error without rows and handles an empty library", async () => {
    api.listSkills.mockRejectedValueOnce(new Error("read rejected"));
    await render();
    expect(host.querySelector('[role="alert"]')?.textContent).toContain("read rejected");
    expect(host.querySelectorAll("button")).toHaveLength(0);

    api = {
      listSkills: vi.fn().mockResolvedValue({ skills: [], count: 0 }),
      getAgentDefinition: vi.fn().mockResolvedValue(definition([])),
      updateAgentDefinition: vi.fn(),
    };
    await render("coder", "/work", api);
    expect(host.textContent).toContain("No skills found.");
    expect(api.updateAgentDefinition).not.toHaveBeenCalled();
  });

  it("ignores a pending save result after the target agent/workspace changes", async () => {
    let finishSave!: () => void;
    api.updateAgentDefinition.mockImplementationOnce(() => new Promise((resolve) => { finishSave = () => resolve(definition(["alpha", "tdd"])); }));
    await render("coder", "/work");
    await act(async () => { row("tdd")?.click(); });
    await render("reviewer", "/elsewhere");
    await act(async () => { finishSave(); await Promise.resolve(); });
    expect(api.getAgentDefinition).toHaveBeenLastCalledWith("reviewer", "/elsewhere");
    expect(row("alpha")?.getAttribute("aria-pressed")).toBe("true");
    expect(row("tdd")?.getAttribute("aria-pressed")).toBe("false");
  });
});
