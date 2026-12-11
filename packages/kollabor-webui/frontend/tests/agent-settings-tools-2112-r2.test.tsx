// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { EngineApi } from "@/api";
import { AgentTools } from "@/components/panels/AgentTools";

const catalog = [
  { name: "file-read", description: "Read a file.", category: "file_ops" },
  { name: "terminal", description: "Run a command.", category: "terminal" },
];
const definition = (tools: string[] | null) => ({ name: "coder", system_prompt: "", description: null, tools, skills: [], layer: "bundled" });

let host: HTMLDivElement;
let root: Root;

async function renderWith(tools: string[] | null) {
  const api = {
    listTools: vi.fn().mockResolvedValue({ tools: catalog, count: catalog.length }),
    getAgentDefinition: vi.fn().mockResolvedValue(definition(tools)),
    updateAgentDefinition: vi.fn().mockResolvedValue(definition(tools)),
  };
  await act(async () => {
    root.render(<AgentTools api={api as unknown as EngineApi} agent="coder" workspace="/work" displayName="Coder" />);
  });
  await act(async () => {});
  return api;
}

function mode(name: string) {
  return [...host.querySelectorAll<HTMLButtonElement>("button")].find((button) => button.textContent === name);
}

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.restoreAllMocks();
});

describe("Agent Settings Tools tab saves only real changes (#2112)", () => {
  it("clicking All Tools while all tools are on saves nothing", async () => {
    const api = await renderWith(null);
    expect(mode("All Tools")?.getAttribute("aria-pressed")).toBe("true");
    await act(async () => mode("All Tools")!.click());
    await act(async () => {});
    expect(api.updateAgentDefinition).not.toHaveBeenCalled();
  });

  it("clicking Selected Tools while a list is selected saves nothing", async () => {
    const api = await renderWith(["file-read"]);
    expect(mode("Selected Tools")?.getAttribute("aria-pressed")).toBe("true");
    await act(async () => mode("Selected Tools")!.click());
    await act(async () => {});
    expect(api.updateAgentDefinition).not.toHaveBeenCalled();
  });
});
