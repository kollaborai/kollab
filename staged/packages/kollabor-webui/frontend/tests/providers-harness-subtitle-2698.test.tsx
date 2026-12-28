// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { EngineApi, Profile } from "@/api";
import { Providers } from "@/components/panels/Providers";

vi.mock("@/components/ui/hover-help", () => ({ HoverHelp: ({ children }: { children: React.ReactNode }) => children }));

const MASK = "••••••••";
const harness = [{ name: "Claude Code", provider: "acp", model: "", acp_command: [MASK], acp_adapter: "claude-agent-acp" } as Profile];

let host: HTMLDivElement;
let root: Root;

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});

describe("Providers names each harness's adapter (#2698)", () => {
  it("shows the adapter in the row and the ACP Command field, not the mask", async () => {
    const api = {
      listProfiles: vi.fn().mockResolvedValue({ profiles: harness, providers: [] }),
      listModelChoices: vi.fn().mockResolvedValue({ choices: [] }),
      listLoadouts: vi.fn().mockResolvedValue({ loadouts: [], count: 0 }),
      getJobs: vi.fn().mockResolvedValue({ default: { use: "", fallback: "" }, voice: { use: "", fallback: "" }, utility: { use: "", fallback: "" } }),
    };
    await act(async () => root.render(<Providers api={api as unknown as EngineApi} />));
    await act(async () => {});
    const row = host.querySelector<HTMLButtonElement>('button[aria-label="Claude Code"]');
    expect(row?.textContent).toContain("claude-agent-acp");
    expect(row?.textContent).not.toContain(MASK);
    const command = [...host.querySelectorAll("h3")].find((heading) => heading.textContent === "ACP Command")?.nextElementSibling;
    expect(command?.textContent).toBe("claude-agent-acp");
  });
});
