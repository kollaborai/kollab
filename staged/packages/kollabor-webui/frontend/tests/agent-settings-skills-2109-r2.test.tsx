// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { EngineApi } from "@/api";
import { AgentSkills } from "@/components/panels/AgentSkills";

const skillRows = [
  { name: "alpha", description: "Alpha details", layer: "bundled" },
  { name: "tdd", description: "Test driven development", layer: "bundled" },
];
const definition = (skills: string[]) => ({ name: "coder", system_prompt: "", description: null, tools: [], skills, layer: "bundled" });

let host: HTMLDivElement;
let root: Root;

function row(name: string) {
  return [...host.querySelectorAll<HTMLButtonElement>("button")].find((button) => button.textContent?.startsWith(name));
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

describe("Agent Settings Skills tab keeps the screen and the saved list in step (#2109)", () => {
  it("a failed save does not roll the rows back while a later click is still saving", async () => {
    let rejectFirst!: (reason: unknown) => void;
    const api = {
      listSkills: vi.fn().mockResolvedValue({ skills: skillRows, count: skillRows.length }),
      getAgentDefinition: vi.fn().mockResolvedValue(definition(["alpha"])),
      updateAgentDefinition: vi
        .fn()
        .mockImplementationOnce(() => new Promise((_resolve, reject) => { rejectFirst = reject; }))
        .mockResolvedValueOnce(definition(["tdd"])),
    };
    await act(async () => {
      root.render(<AgentSkills api={api as unknown as EngineApi} agent="coder" workspace="/work" />);
    });
    await act(async () => {});

    await act(async () => row("tdd")!.click());
    await act(async () => row("alpha")!.click());
    await act(async () => rejectFirst(new Error("save rejected")));
    await act(async () => {});
    await act(async () => {});

    const saved = api.updateAgentDefinition.mock.calls.at(-1)?.[1]?.skills;
    expect(api.updateAgentDefinition).toHaveBeenCalledTimes(2);
    expect(saved).toEqual(["tdd"]);
    expect(row("tdd")?.getAttribute("aria-pressed")).toBe("true");
    expect(row("alpha")?.getAttribute("aria-pressed")).toBe("false");
  });
});
