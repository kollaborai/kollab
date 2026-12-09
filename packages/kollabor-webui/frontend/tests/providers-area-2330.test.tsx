// @vitest-environment jsdom
import { act, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { EngineApi } from "@/api";
import { APP_SETTINGS_TABS, SETTINGS_TABS } from "@/components/panels/panel-model";
import { Providers } from "@/components/panels/Providers";
import { TooltipProvider } from "@/components/ui/tooltip";

vi.mock("@/components/ui/hover-help", () => ({
  HoverHelp: ({ children, text, className }: { children: ReactNode; text: string; className?: string }) => <span data-hover-help={text} className={className}>{children}<button type="button" aria-label="What is this?" /></span>,
}));

const profiles = [
  { name: "Codex", provider: "acp", model: "", acp_adapter: "codex-acp", env_keys: ["CODEX_HOME"] },
  { name: "Anthropic API", provider: "anthropic", model: "claude-sonnet-5-5", api_key_set: true },
  { name: "Local Models", provider: "openai-compatible", model: "qwen3-32b", base_url: "http://localhost:1234/v1" },
];
const loadouts = [
  { name: "Sonnet High", provider_profile: "Anthropic API", model: "claude-sonnet-5-5", effort: "high" },
  { name: "Local Medium", provider_profile: "Local Models", model: "qwen3-32b", effort: "medium" },
];
const emptyJobs = {
  default: { use: "", fallback: "" },
  voice: { use: "", fallback: "" },
  utility: { use: "", fallback: "" },
};

let host: HTMLDivElement;
let root: Root;
let currentJobs: typeof emptyJobs;
let api: {
  listProfiles: ReturnType<typeof vi.fn>;
  listModelChoices: ReturnType<typeof vi.fn>;
  testProfile: ReturnType<typeof vi.fn>;
  deleteProfile: ReturnType<typeof vi.fn>;
  listLoadouts: ReturnType<typeof vi.fn>;
  createLoadout: ReturnType<typeof vi.fn>;
  updateLoadout: ReturnType<typeof vi.fn>;
  deleteLoadout: ReturnType<typeof vi.fn>;
  getJobs: ReturnType<typeof vi.fn>;
  putJobs: ReturnType<typeof vi.fn>;
};

async function render(propsApi = api, onAddProvider?: () => void) {
  await act(async () => { root.render(<TooltipProvider><Providers api={propsApi as unknown as EngineApi} onAddProvider={onAddProvider} /></TooltipProvider>); });
  await act(async () => {});
}
function button(label: string) {
  return [...document.querySelectorAll<HTMLButtonElement>("button")].find((item) =>
    item.getAttribute("aria-label") === label || item.textContent?.trim() === label,
  );
}
async function click(label: string) {
  const item = button(label);
  if (!item) throw new Error(`Missing button: ${label}`);
  await act(async () => item.click());
}
function input(label: string) {
  const element = document.querySelector<HTMLInputElement>(`[aria-label="${label}"]`);
  if (!element) throw new Error(`Missing input: ${label}`);
  return element;
}
async function change(label: string, value: string) {
  const element = input(label);
  await act(async () => {
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set;
    setter?.call(element, value);
    element.dispatchEvent(new Event("input", { bubbles: true }));
    element.dispatchEvent(new Event("change", { bubbles: true }));
  });
}
async function chooseModelOption(value: string) {
  const trigger = document.querySelector<HTMLButtonElement>('[data-slot="select-trigger"][aria-label="Model"]');
  if (!trigger) throw new Error("Missing Model select");
  await act(async () => {
    trigger.focus();
    trigger.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowDown", bubbles: true }));
  });
  await act(async () => {});
  const option = [...document.querySelectorAll<HTMLElement>('[role="option"]')].find((item) => item.textContent?.trim() === value);
  if (!option) throw new Error(`Missing Model option: ${value}`);
  await act(async () => option.click());
}

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { configurable: true, value: vi.fn() });
  host = document.createElement("div"); document.body.append(host); root = createRoot(host);
  currentJobs = structuredClone(emptyJobs);
  api = {
    listProfiles: vi.fn().mockResolvedValue({ profiles, providers: [] }),
    listModelChoices: vi.fn().mockResolvedValue({ choices: [
      { profile: "Anthropic API", provider: "anthropic", model: "claude-sonnet-5-5", effort: "" },
      { profile: "Anthropic API", provider: "anthropic", model: "claude-opus-5-5", effort: "" },
      { profile: "Codex", provider: "acp", model: "gpt-5", effort: "" },
      { profile: "Local Models", provider: "openai-compatible", model: "qwen3-32b", effort: "" },
      { profile: "Local Models", provider: "openai-compatible", model: "llama-4-scout", effort: "" },
      { profile: "Local Models", provider: "openai-compatible", model: "nomic-embed-text", effort: "" },
    ] }),
    testProfile: vi.fn().mockResolvedValue({ success: true, message: "Connected" }),
    deleteProfile: vi.fn().mockResolvedValue({ deleted: true }),
    listLoadouts: vi.fn().mockResolvedValue({ loadouts, count: loadouts.length }),
    createLoadout: vi.fn().mockResolvedValue(loadouts[0]),
    updateLoadout: vi.fn().mockResolvedValue(loadouts[0]),
    deleteLoadout: vi.fn().mockResolvedValue({ deleted: "Sonnet High", cleared: [] }),
    getJobs: vi.fn().mockImplementation(async () => structuredClone(currentJobs)),
    putJobs: vi.fn().mockImplementation(async (body) => {
      for (const [job, fields] of Object.entries(body)) currentJobs[job as keyof typeof currentJobs] = { ...currentJobs[job as keyof typeof currentJobs], ...fields };
      return structuredClone(currentJobs);
    }),
  };
});
afterEach(async () => { await act(async () => root.unmount()); host.remove(); vi.restoreAllMocks(); });

describe("Settings Providers area (#2330)", () => {
  it("adds Providers immediately after Agent Types in Settings", () => {
    expect(SETTINGS_TABS.findIndex(({ id }) => id === "providers")).toBe(SETTINGS_TABS.findIndex(({ id }) => id === "agent-types") + 1);
    expect(SETTINGS_TABS.find(({ id }) => id === "providers")?.label).toBe("Providers");
    expect(APP_SETTINGS_TABS.some(({ id }) => id === "loadouts" || id === "model" || id === "setup")).toBe(false);
  });

  it("keeps the Providers area on screen when Profiles or model choices come back without a list", async () => {
    api.listLoadouts.mockResolvedValue({});
    api.listModelChoices.mockResolvedValue({});
    api.getJobs.mockResolvedValue({});
    await render();
    expect(host.textContent).toContain("Harnesses");
    expect(host.textContent).toContain("Profiles");
  });

  it("groups harnesses and direct connections and shows their details", async () => {
    await render();
    expect(host.textContent).toContain("Harnesses");
    expect(host.textContent).toContain("Direct Connections");
    expect(host.textContent).toContain("Codex");
    expect(host.textContent).toContain("Anthropic API");
    expect(host.textContent).toContain("ACP Command");
    expect(host.textContent).toContain("Environment Variables");
    expect(host.textContent).toContain("••••••••");
    expect(host.textContent).not.toContain("super-secret");
  });

  it("shows direct and custom endpoint details", async () => {
    await render();
    await click("Local Models");
    expect(host.textContent).toContain("API Format");
    expect(host.textContent).toContain("OpenAI Format");
    expect(host.textContent).toContain("Anthropic Format");
    expect(host.textContent).toContain("Base URL");
    expect(host.textContent).toContain("http://localhost:1234/v1");
    await click("Anthropic API");
    expect(host.textContent).toContain("Direct Connection");
    expect(host.textContent).toContain("claude-sonnet-5-5");
  });

  it("treats an Anthropic hostname lookalike as a custom endpoint", async () => {
    api.listProfiles.mockResolvedValue({ profiles: [
      {
        name: "Anthropic Lookalike",
        provider: "anthropic",
        model: "claude-test",
        base_url: "https://api.anthropic.com.attacker.test/v1",
      },
    ], providers: [] });
    await render();
    await click("Anthropic Lookalike");

    const details = host.querySelector('[aria-label="Anthropic Lookalike Provider Details"]');
    expect(details?.textContent).toContain("Custom Endpoint");
  });

  it("shows masked key and configured or default server address above the direct model catalog", async () => {
    await render();
    await click("Anthropic API");
    const details = host.querySelector('[aria-label="Anthropic API Provider Details"]')!;
    const headings = [...details.querySelectorAll("h3")].map((item) => item.textContent?.trim());
    expect(headings).not.toContain("Kind");
    expect(headings).not.toContain("Model");
    expect(details.textContent).toContain("API Key");
    expect(details.textContent).toContain("••••••••");
    expect(details.textContent).toContain("Server Address");
    expect(details.textContent).toContain("Default (api.anthropic.com)");
    expect(details.querySelector('[aria-label="Models"]')).toBeTruthy();
    expect(details.textContent.indexOf("Server Address")).toBeLessThan(details.textContent.indexOf("Models"));
  });

  it("drills into one provider on phone and exposes a back row, chevron, Edit, and bottom actions", async () => {
    await render();
    const list = button("Local Models");
    expect(list?.querySelector("svg")).toBeTruthy();
    expect(list?.className).toContain("pointer-coarse:min-h-11");
    await click("Local Models");
    expect(button("‹ Providers")).toBeTruthy();
    expect(button("Edit")).toBeTruthy();
    expect(document.querySelector('[aria-label="Phone Check Connection"]')?.className).toContain("w-full");
    expect(host.querySelector('[aria-label="Remove Provider"]')?.tagName).toBe("BUTTON");
  });

  it("shows saved provider models with search and disabled visibility controls", async () => {
    await render();
    await click("Local Models");
    const details = host.querySelector('[aria-label="Local Models Provider Details"]');
    expect(details?.textContent).toContain("Models 3");
    expect(details?.textContent).not.toContain("Check Connection to list models.");
    expect(details?.querySelector('[aria-label="Search models"]')).toBeTruthy();
    const modelRows = details?.querySelectorAll('[data-model-row]') ?? [];
    expect(modelRows.length).toBe(3);
    expect(details?.textContent).toContain("Choosing which models show: Not built yet.");
    expect(details?.querySelectorAll('[role="switch"]')).toHaveLength(3);
    expect([...details?.querySelectorAll<HTMLElement>('[role="switch"]') ?? []].every((item) => item.getAttribute("aria-checked") === "true" && item.hasAttribute("data-disabled"))).toBe(true);
    expect([...details?.querySelectorAll<HTMLButtonElement>("button") ?? []].filter((item) => /All On|All Off/.test(item.textContent ?? "")).every((item) => item.disabled)).toBe(true);
    expect(button("Refresh Catalog")).toBeTruthy();
    expect(details?.querySelector('[data-model-catalog]')?.className).toContain("overflow-y-auto");
    expect(details?.querySelector('[data-model-catalog]')?.className).toContain("max-sm:overflow-visible");
  });

  it("refreshes the selected provider model catalog after Check Connection", async () => {
    await render();
    await click("Local Models");
    api.listModelChoices.mockResolvedValueOnce({ choices: [
      { profile: "Local Models", provider: "openai-compatible", model: "new-model-from-check", effort: "" },
    ] });
    await click("Phone Check Connection");
    expect(api.testProfile).toHaveBeenCalledWith("Local Models");
    expect(api.listModelChoices).toHaveBeenLastCalledWith("", true);
    const details = host.querySelector('[aria-label="Local Models Provider Details"]');
    expect(details?.textContent).toContain("new-model-from-check");
    expect(details?.textContent).not.toContain("llama-4-scout");
  });

  it("filters the model rows without changing the saved model count", async () => {
    await render();
    await click("Local Models");
    await change("Search models", "llama");
    const details = host.querySelector('[aria-label="Local Models Provider Details"]');
    expect(details?.querySelectorAll("[data-model-row]")).toHaveLength(1);
    expect(details?.textContent).toContain("Models 3");
    expect(details?.textContent).toContain("llama-4-scout");
    expect(details?.textContent).not.toContain("nomic-embed-text");
    await change("Search models", "no-such-model");
    expect(details?.textContent).toContain("No models match this search.");
    expect(details?.querySelectorAll("[data-model-row]")).toHaveLength(0);
  });

  it("uses destructive AlertDialogs for both removal flows", async () => {
    await render();
    await click("Local Models");
    await click("Remove");
    expect(document.body.querySelector('[data-slot="alert-dialog-content"]')).toBeTruthy();
    expect(document.body.textContent).toContain("Remove Local Models?");
    expect(document.body.textContent).toContain("Local Medium");
  });

  it("shows skeleton rows during initial loading and help beside Profiles", async () => {
    api.listProfiles.mockReturnValue(new Promise(() => {}));
    await render();
    expect(host.querySelectorAll('[data-slot="skeleton"]').length).toBeGreaterThan(0);
    expect(host.textContent).not.toContain("Loading Providers");
    await act(async () => root.render(<TooltipProvider><Providers api={{ ...api, listProfiles: vi.fn().mockResolvedValue({ profiles, providers: [] }) } as unknown as EngineApi} /></TooltipProvider>));
    await act(async () => {});
    expect(host.querySelector('[aria-label="What is this?"]')).toBeTruthy();
  });

  it("shows the empty state and Add Provider action", async () => {
    api.listProfiles.mockResolvedValueOnce({ profiles: [], providers: [] });
    const onAddProvider = vi.fn();
    await render(api, onAddProvider);
    expect(host.textContent).toContain("No Providers Yet");
    expect(button("Add Provider")).toBeTruthy();
    await click("Add Provider");
    expect(onAddProvider).toHaveBeenCalledOnce();
  });

  it("uses sentence style for an empty Profiles list", async () => {
    api.listLoadouts.mockResolvedValueOnce({ loadouts: [], count: 0 });
    await render();
    const emptyMessage = [...(host.querySelector('[aria-label="Profiles"]')?.querySelectorAll("p") ?? [])]
      .find((item) => item.textContent?.startsWith("No Profiles"));
    expect(emptyMessage?.textContent).toBe("No Profiles yet.");
  });

  it("gives editable fields coarse-pointer targets and the Profiles help a 44px hit area", async () => {
    await render();
    await click("New Profile");
    expect(input("Profile Name").className).toContain("pointer-coarse:min-h-11");
    await click("Cancel");
    const help = host.querySelector<HTMLElement>("[data-hover-help]");
    expect(help?.className).toContain("[&>button]:pointer-coarse:min-h-11");
    expect(help?.className).toContain("[&>button]:pointer-coarse:min-w-11");
  });

  it("keeps engine built-in and auto-detected profiles out of the added Providers list", async () => {
    api.listProfiles.mockResolvedValueOnce({ profiles: [
      { name: "default", provider: "auto", is_builtin: true },
      { name: "claude-code", provider: "acp", is_builtin: true },
      { name: "codex-cli", provider: "acp", is_builtin: true },
      { name: "openrouter-auto", provider: "openrouter", is_builtin: true },
    ], providers: [] });
    await render();
    expect(host.textContent).toContain("No Providers Yet");
    expect(host.textContent).not.toContain("claude-code");
    expect(host.textContent).not.toContain("codex-cli");
    expect(host.textContent).not.toContain("openrouter-auto");
  });

  it("steps a job cell through Use, Fallback and off, re-reading after each write", async () => {
    await render();
    await click("Sonnet High Default off");
    expect(api.putJobs).toHaveBeenLastCalledWith({ default: { use: "Sonnet High" } });
    expect(api.getJobs).toHaveBeenCalledTimes(2);
    await click("Sonnet High Default Use");
    expect(api.putJobs).toHaveBeenLastCalledWith({ default: { use: "", fallback: "Sonnet High" } });
    await click("Sonnet High Default Fallback");
    expect(api.putJobs).toHaveBeenLastCalledWith({ default: { fallback: "" } });
    expect(api.getJobs).toHaveBeenCalledTimes(4);
  });

  it("shows the single Use-Fallback-off instruction and a check mark on Use cells", async () => {
    currentJobs.default.use = "Sonnet High";
    await render();
    expect(host.textContent).toContain("Tap or click a job cell to set Use, then Fallback, then off.");
    expect(host.textContent).not.toContain("Tap a Profile to set Use");
    expect(button("Sonnet High Default Use")?.querySelector("svg")).toBeTruthy();
  });

  it("keeps profile job columns aligned and phone job cells at least 44px wide", async () => {
    await render();
    const header = host.querySelector('[data-testid="profile-job-header"]');
    const row = host.querySelector('[data-testid="profile-job-row"]');
    expect(header?.getAttribute("class")).toContain("grid-cols-[minmax(240px,1fr)_repeat(3,100px)_64px]");
    expect(row?.getAttribute("class")).toContain("grid-cols-[minmax(240px,1fr)_repeat(3,100px)_64px]");
    expect(button("Sonnet High Default off")?.className).toContain("min-w-11");
  });

  it("shows the server error when a job update is refused", async () => {
    api.putJobs.mockRejectedValueOnce(Object.assign(new Error("Bad Request"), { body: { detail: { voice: "Voice needs a direct connection" } } }));
    await render();
    await click("Sonnet High Voice off");
    expect(host.querySelector('[role="alert"]')?.textContent).toContain("Voice needs a direct connection");
  });

  it("creates a Profile from the form", async () => {
    await render();
    await click("New Profile");
    await change("Profile Name", "New Local");
    await chooseModelOption("claude-sonnet-5-5");
    await click("Save Profile");
    expect(api.createLoadout).toHaveBeenCalledWith(expect.objectContaining({
      name: "New Local", provider_profile: "Anthropic API", model: "claude-sonnet-5-5",
    }));
  });

  it("never renders the internal loadout term", async () => {
    await render();
    expect(host.textContent?.toLowerCase()).not.toContain("loadout");
    expect(host.textContent).toContain("Utility job: Not built yet. Nothing uses it today.");
  });

  it("keeps the Utility job visible with its accurate implementation footnote", async () => {
    await render();
    expect(host.textContent).toContain("Utility");
    expect(host.textContent).toContain("Utility job: Not built yet. Nothing uses it today.");
  });

  it("keeps Profiles on the provider list and shows models on provider details", async () => {
    await render();
    await click("Local Models");
    const details = host.querySelector('[aria-label="Local Models Provider Details"]');
    expect(details?.querySelector('[aria-label="Profiles"]') ?? null).toBeNull();
    expect(details?.textContent).toContain("Models");
    expect(details?.textContent).toContain("Models 3");
    const profilesHeading = [...host.querySelectorAll("h2")].find((item) => item.textContent?.includes("Profiles"));
    expect(profilesHeading?.querySelector('[aria-label="What is this?"]')).toBeTruthy();
    expect(profilesHeading?.querySelector("[data-hover-help]")?.getAttribute("data-hover-help")).toContain("Default is for standard chats.");
  });

  it("lists Profiles affected by provider removal and uses concise destructive copy", async () => {
    await render();
    await click("Local Models");
    await click("Remove");
    expect(document.body.textContent).toContain("Remove Local Models?");
    expect(document.body.textContent).toContain("Local Medium");
  });

  it("uses selects for model and effort, and omits unset effort from Profile rows", async () => {
    api.listLoadouts.mockResolvedValue({ loadouts: [...loadouts, {
      name: "No Effort", provider_profile: "Local Models", model: "qwen3-32b", effort: "",
    }], count: 3 });
    await render();
    expect(host.textContent).not.toContain(" · None");
    await click("New Profile");
    expect(document.body.querySelector('[data-slot="select-trigger"][aria-label="Model"]')).toBeTruthy();
    expect(document.body.querySelector('[data-slot="select-trigger"][aria-label="Effort"]')).toBeTruthy();
    expect(document.body.textContent).toContain("Choose a model");
  });

  it("uses one dialog width for New Profile, Edit Profile, and Remove", async () => {
    await render();
    await click("New Profile");
    const newWidth = document.body.querySelector('[data-slot="dialog-content"]')?.className;
    await click("Cancel");
    const edits = [...host.querySelectorAll<HTMLButtonElement>("button")].filter((item) => item.textContent?.trim() === "Edit");
    await act(async () => edits.at(-1)?.click());
    const editWidth = document.body.querySelector('[data-slot="dialog-content"]')?.className;
    await click("Delete");
    const removeWidth = document.body.querySelector('[data-slot="alert-dialog-content"]')?.className;
    expect(newWidth).toContain("max-w-2xl");
    expect(editWidth).toContain("max-w-2xl");
    expect(removeWidth).toContain("max-w-2xl");
  });

  it("keeps the phone detail focused on one provider with bottom actions", async () => {
    await render();
    await click("Local Models");
    const details = host.querySelector('[aria-label="Local Models Provider Details"]');
    expect(details?.firstElementChild?.textContent).toContain("‹ Providers");
    expect(details?.querySelector('[aria-label="Remove Provider"]')?.tagName).toBe("BUTTON");
    expect(details?.className).toContain("h-[calc(100dvh-3.5rem)]");
    expect(details?.querySelector('[aria-label="Phone Check Connection"]')?.parentElement?.className).toContain("shrink-0");
    expect(details?.querySelector('[aria-label="Remove Provider"]')?.textContent).toBe("Remove Provider");
  });

  it("opens the saved masked environment editor directly from Add Variable", async () => {
    await render();
    await click("Codex");
    await click("Add Variable");
    expect(document.body.textContent).toContain("Environment Variables");
    expect(document.body.querySelector('[aria-label="Environment name 1"]')?.getAttribute("readonly")).not.toBeNull();
    expect(document.body.querySelector('[aria-label="Environment value 1"]')?.getAttribute("placeholder")).toBe("••••••••");
  });

  it("shows a dash instead of None when a harness has no arguments", async () => {
    api.listProfiles.mockResolvedValueOnce({ profiles: [
      { name: "Bare Harness", provider: "acp", acp_command: ["runner"] },
    ], providers: [] });
    await render();
    await click("Bare Harness");
    const argumentsLabel = [...host.querySelectorAll("h3")].find((item) => item.textContent === "Arguments");
    expect(argumentsLabel?.nextElementSibling?.textContent).toBe("—");
    expect(argumentsLabel?.nextElementSibling?.textContent).not.toBe("None");
  });

  it("shows a masked key only when the engine confirms credentials exist", async () => {
    api.listProfiles.mockResolvedValueOnce({ profiles: [
      { name: "Keyless Local", provider: "custom", base_url: "http://localhost:1234/v1", api_key_set: false },
      { name: "Keyed Anthropic", provider: "anthropic", model: "claude-test", api_key_set: true },
    ], providers: [] });
    await render();
    await click("Keyless Local");
    const custom = host.querySelector('[aria-label="Keyless Local Provider Details"]');
    expect(custom?.textContent).toContain("Not set (optional)");
    expect(custom?.textContent).not.toContain("••••••••");
    await click("‹ Providers");
    await click("Keyed Anthropic");
    const keyed = host.querySelector('[aria-label="Keyed Anthropic Provider Details"]');
    expect(keyed?.textContent).toContain("••••••••");
    expect(keyed?.textContent).not.toContain("Not set (optional)");
  });

  it("gives the empty-state Add Provider action a coarse-pointer target", async () => {
    api.listProfiles.mockResolvedValueOnce({ profiles: [], providers: [] });
    await render();
    expect(button("Add Provider")?.className).toContain("pointer-coarse:min-h-11");
  });

  it("gives Profile selects and every menu option coarse-pointer targets", async () => {
    await render();
    await click("New Profile");
    for (const label of ["Provider", "Model", "Effort"]) {
      expect(document.querySelector(`[data-slot="select-trigger"][aria-label="${label}"]`)?.className).toContain("pointer-coarse:min-h-11");
    }
    for (const [label, menuItem] of [["Provider", "Codex"], ["Model", "claude-sonnet-5-5"], ["Effort", "High"]]) {
      await click(label);
      await act(async () => {});
      const options = [...document.querySelectorAll<HTMLElement>('[role="option"]')];
      expect(options.length).toBeGreaterThan(0);
      expect(options.every((item) => item.className.includes("pointer-coarse:min-h-11"))).toBe(true);
      await act(async () => options.find((item) => item.textContent?.trim() === menuItem)?.click());
    }
  });
});
