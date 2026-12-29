// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { EngineApi, Profile } from "@/api";
import { Providers } from "@/components/panels/Providers";

vi.mock("@/components/ui/hover-help", () => ({ HoverHelp: ({ children }: { children: React.ReactNode }) => children }));

const jobs = { default: { use: "", fallback: "" }, voice: { use: "", fallback: "" }, utility: { use: "", fallback: "" } };
let host: HTMLDivElement;
let root: Root;
let profiles: Profile[];
const api = {
  listProfiles: vi.fn(async () => ({ profiles, providers: [] })),
  listModelChoices: vi.fn(async () => ({ choices: [] })),
  listLoadouts: vi.fn(async () => ({ loadouts: [], count: 0 })),
  getJobs: vi.fn(async () => structuredClone(jobs)),
  testProfile: vi.fn(async () => ({ success: true, message: "Connected" })),
};

const row = (name: string) => host.querySelector<HTMLButtonElement>(`button[aria-label="${name}"]`)!;
const detailSubtitle = (name: string) => [...host.querySelectorAll("h2")].find((heading) => heading.textContent === name)?.parentElement?.querySelector("p")?.textContent ?? "";
const render = async () => {
  await act(async () => root.render(<Providers api={api as unknown as EngineApi} />));
  await act(async () => {});
};

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { configurable: true, value: vi.fn() });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  profiles = [
    { name: "Claude Code", provider: "acp", acp_command: ["••••••••"], sign_in_status: "signed_in" },
    { name: "Codex", provider: "acp", acp_command: ["••••••••"], sign_in_status: "not_signed_in" },
    { name: "Gemini", provider: "acp", acp_command: ["••••••••"] },
    { name: "ChatGPT", provider: "openai_responses", sign_in_status: "signed_in", model: "gpt" },
    { name: "Anthropic API", provider: "anthropic", model: "claude-sonnet-5-5" },
  ];
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.clearAllMocks();
});

describe("harness sign-in status on Providers rows (#2342)", () => {
  it("shows the status the engine knows and nothing when it does not know", async () => {
    await render();
    expect(row("Claude Code").textContent).toContain("Signed In");
    expect(row("Codex").textContent).toContain("Not Signed In");
    expect(row("Gemini").textContent).not.toMatch(/Signed In/);
    expect(row("Anthropic API").textContent).not.toMatch(/Signed In/);
    expect(row("ChatGPT").textContent).toContain("Signed In");
  });

  it("shows the selected harness's status in its detail too", async () => {
    await render();
    expect(host.textContent).toContain("Harness · Signed In · Agent app started over ACP");
    await act(async () => row("Gemini").click());
    expect(host.textContent).toContain("Harness · Agent app started over ACP");
    await act(async () => row("ChatGPT").click());
    expect(detailSubtitle("ChatGPT")).toContain("Signed In");
  });

  it("reloads the list after Check Connection so the row shows the new status", async () => {
    await render();
    await act(async () => row("Gemini").click());
    profiles = profiles.map((p) => (p.name === "Gemini" ? { ...p, sign_in_status: "signed_in" } : p));
    const check = [...host.querySelectorAll("button")].find((b) => b.textContent === "Check Connection")!;
    await act(async () => check.click());
    await act(async () => {});
    expect(api.testProfile).toHaveBeenCalledWith("Gemini");
    expect(row("Gemini").textContent).toContain("Signed In");
  });
});
