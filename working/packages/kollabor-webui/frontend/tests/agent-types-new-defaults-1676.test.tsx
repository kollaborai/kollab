// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { EngineApi } from "@/api";
import { AgentTypes } from "@/components/panels/AgentTypes";

let host: HTMLDivElement;
let root: Root;
let api: {
  listAgentTypes: ReturnType<typeof vi.fn>;
  createAgentType: ReturnType<typeof vi.fn>;
  listTools: ReturnType<typeof vi.fn>;
  listSkills: ReturnType<typeof vi.fn>;
  listProfiles: ReturnType<typeof vi.fn>;
};

async function render() {
  await act(async () => { root.render(<AgentTypes api={api as unknown as EngineApi} />); });
  await act(async () => {});
}

async function click(name: string) {
  const item = [...host.querySelectorAll<HTMLButtonElement>("button")].find((button) => button.textContent?.includes(name));
  if (!item) throw new Error(`Missing button: ${name}`);
  await act(async () => item.click());
}

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  api = {
    listAgentTypes: vi.fn().mockResolvedValue({ types: [], count: 0 }),
    createAgentType: vi.fn().mockResolvedValue({
      slug: "new-agent-type", name: "New Agent Type", description: "", version: 1,
      updated_at: "2026-12-01T00:00:00Z", section_order: [], enabled_sections: [],
      tools: ["terminal"], skills: ["code-review"], sections: [],
    }),
    listTools: vi.fn().mockResolvedValue({ tools: [{ name: "terminal", description: "Run commands" }, { name: "file-read", description: "Read files" }], count: 2 }),
    listSkills: vi.fn().mockResolvedValue({ skills: [{ name: "code-review", description: "Review code" }], count: 1 }),
    listProfiles: vi.fn().mockResolvedValue({ profiles: [], providers: [] }),
  };
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.restoreAllMocks();
});

describe("new Agent Type defaults (#1676)", () => {
  it("loads tool and skill choices and saves selected defaults", async () => {
    await render();
    await click("New Agent Type");
    await click("Selected Tools");

    expect(host.textContent).toContain("terminal");
    expect(host.textContent).toContain("code-review");
    expect(api.listTools).toHaveBeenCalledOnce();
    expect(api.listSkills).toHaveBeenCalledOnce();

    await click("file-read");
    await click("code-review");
    await click("Save Agent Type");

    expect(api.createAgentType).toHaveBeenCalledWith({
      name: "New Agent Type", description: "", section_order: [], enabled_sections: [],
      tools: ["terminal"], skills: ["code-review"], sections: [],
    });
  });
});
