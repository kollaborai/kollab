// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { EngineApi, Profile } from "@/api";
import { AddProviderDialog, MORE_PROVIDERS } from "@/components/panels/AddProviderDialog";

vi.mock("@/components/ui/dialog", async () => {
  const React = await import("react");
  const block = ({ children }: { children?: React.ReactNode }) => React.createElement("div", null, children);
  return {
    Dialog: ({ open, children }: { open?: boolean; children?: React.ReactNode }) => open ? React.createElement("div", null, children) : null,
    DialogContent: ({ children, ...props }: React.HTMLAttributes<HTMLDivElement>) => React.createElement("div", { ...props, "data-slot": "dialog-content" }, children), DialogDescription: block, DialogFooter: ({ children, ...props }: React.HTMLAttributes<HTMLDivElement>) => React.createElement("div", { ...props, "data-slot": "dialog-footer" }, children), DialogHeader: block,
    DialogTitle: ({ children }: { children?: React.ReactNode }) => React.createElement("h2", null, children),
  };
});
vi.mock("@/components/ui/hover-help", () => ({ HoverHelp: ({ children }: { children: React.ReactNode }) => children }));

const emptyJobs = {
  default: { use: "", fallback: "" },
  voice: { use: "", fallback: "" },
  utility: { use: "", fallback: "" },
};
const existing: Profile[] = [{ name: "Anthropic", provider: "anthropic", model: "claude-sonnet-5-5" }];

let host: HTMLDivElement;
let root: Root;
let api: Record<string, ReturnType<typeof vi.fn>>;

async function renderDialog(props: Record<string, unknown> = {}) {
  await act(async () => root.render(
    <AddProviderDialog
      api={api as unknown as EngineApi}
      profiles={existing}
      open
      onOpenChange={() => {}}
      onSaved={() => {}}
      {...props}
    />,
  ));
  await act(async () => {});
}
async function click(label: string) {
  const target = [...document.querySelectorAll<HTMLButtonElement>("button")].find((item) =>
    item.getAttribute("aria-label") === label || item.textContent?.trim().includes(label),
  );
  if (!target) throw new Error(`Missing button: ${label}`);
  await act(async () => target.click());
}
async function fill(label: string, value: string) {
  const target = document.querySelector<HTMLInputElement | HTMLSelectElement>(`[aria-label="${label}"]`);
  if (!target) throw new Error(`Missing input: ${label}`);
  await act(async () => {
    if (target instanceof HTMLInputElement) {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set;
      setter?.call(target, value);
    } else {
      target.value = value;
    }
    target.dispatchEvent(new Event("input", { bubbles: true }));
    target.dispatchEvent(new Event("change", { bubbles: true }));
  });
}
beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { configurable: true, value: vi.fn() });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  api = {
    listProfiles: vi.fn().mockResolvedValue({ profiles: existing, providers: [] }),
    listModelChoices: vi.fn().mockResolvedValue({ choices: [
      { profile: "New Provider", provider: "anthropic", model: "claude-sonnet-5-5", effort: "" },
    ] }),
    createProfile: vi.fn().mockResolvedValue({ name: "New Provider", provider: "anthropic" }),
    updateProfile: vi.fn().mockResolvedValue({ name: "Anthropic", provider: "anthropic" }),
    testProfile: vi.fn().mockResolvedValue({ success: true, message: "Connected" }),
    checkProvider: vi.fn().mockResolvedValue({ success: true, message: "Connected", models: ["claude-sonnet-5-5"] }),
    createLoadout: vi.fn().mockResolvedValue({ name: "claude-sonnet-5-5" }),
    listLoadouts: vi.fn().mockResolvedValue({ loadouts: [], count: 0 }),
    getJobs: vi.fn().mockResolvedValue(structuredClone(emptyJobs)),
    putJobs: vi.fn().mockResolvedValue(emptyJobs),
    panelAction: vi.fn().mockResolvedValue({ ok: true, panel: { context: { oauth_flow_id: "flow-1" } } }),
  };
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.restoreAllMocks();
});


const VERIFIED: Array<[string, string]> = [
  ["Cerebras", "https://api.cerebras.ai/v1"],
  ["DeepInfra", "https://api.deepinfra.com/v1/openai"],
  ["DeepSeek", "https://api.deepseek.com"],
  ["Fireworks AI", "https://api.fireworks.ai/inference/v1"],
  ["Groq", "https://api.groq.com/openai/v1"],
  ["Hugging Face", "https://router.huggingface.co/v1"],
  ["Mistral", "https://api.mistral.ai/openai/v1"],
  ["Moonshot (Kimi)", "https://api.moonshot.ai/v1"],
  ["Nebius Token Factory", "https://api.tokenfactory.nebius.com/v1"],
  ["Perplexity", "https://api.perplexity.ai"],
  ["Together AI", "https://api.together.ai/v1"],
  ["xAI", "https://api.x.ai/v1"],
  ["Z.ai", "https://api.z.ai/api/paas/v4"],
];
const inputValue = (label: string) => document.querySelector<HTMLInputElement>(`[aria-label="${label}"]`)?.value;

describe("Add Provider: more API providers (#2344)", () => {
  it("lists only providers whose base URL was read from their own docs", () => {
    expect(MORE_PROVIDERS.map((item) => [item.label, item.baseUrl])).toEqual(VERIFIED);
  });

  it("finds a provider by name and saves it as an OpenAI format Custom Endpoint", async () => {
    await renderDialog();
    expect(host.textContent).not.toContain("Together...Not built yet");
    await fill("More API providers", "gro");
    const results = [...host.querySelectorAll("button")].filter((button) => button.textContent?.includes("api."));
    expect(results).toHaveLength(1);
    expect(results[0].textContent).toContain("Groq");
    expect(results[0].textContent).toContain("api.groq.com");
    await click("Groq");
    await click("Next");
    expect(inputValue("Name")).toBe("Groq");
    await click("Next");
    expect(inputValue("Base URL")).toBe("https://api.groq.com/openai/v1");
    api.checkProvider.mockResolvedValue({ success: true, message: "Connected", models: ["llama-3.3-70b-versatile"] });
    await fill("API Key", "groq-key");
    await click("Check Connection");
    await click("Add Provider");
    expect(api.createProfile).toHaveBeenCalledWith(expect.objectContaining({
      name: "Groq", provider: "custom", base_url: "https://api.groq.com/openai/v1",
    }));
  });

  it("says so when no provider matches", async () => {
    await renderDialog();
    await fill("More API providers", "no-such-provider");
    expect(host.textContent).toContain("No provider matches. Custom Endpoint takes any other OpenAI format API.");
  });

  it("drops the picked provider and its address when a tile is clicked", async () => {
    await renderDialog();
    await fill("More API providers", "deep");
    await click("DeepSeek");
    await click("Custom Endpoint");
    await click("Next");
    expect(inputValue("Name")).not.toBe("DeepSeek");
    await click("Next");
    expect(inputValue("Base URL")).toBe("");
  });

  it("drops the picked provider and its address when the search is edited", async () => {
    await renderDialog();
    await fill("More API providers", "deep");
    await click("DeepSeek");
    await fill("More API providers", "gro");
    await click("Next");
    expect(inputValue("Name")).not.toBe("DeepSeek");
    await click("Next");
    expect(inputValue("Base URL")).toBe("");
  });

  it("brings the matches into view as you type", async () => {
    await renderDialog();
    vi.mocked(HTMLElement.prototype.scrollIntoView).mockClear();
    await fill("More API providers", "de");
    expect(HTMLElement.prototype.scrollIntoView).toHaveBeenCalledWith({ block: "nearest" });
  });

  it("asks for the key of a picked API provider instead of calling it optional", async () => {
    await renderDialog();
    await fill("More API providers", "groq");
    await click("Groq");
    await click("Next");
    await click("Next");
    expect(document.querySelector('label[for="provider-api-key"]')?.textContent).toBe("API Key");
    expect(document.querySelector<HTMLInputElement>('[aria-label="API Key"]')?.placeholder).not.toBe("Optional");
  });
});
