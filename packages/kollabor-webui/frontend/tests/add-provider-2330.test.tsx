// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { EngineApi, Profile } from "@/api";
import { AddProviderDialog } from "@/components/panels/AddProviderDialog";
import { Providers } from "@/components/panels/Providers";
import { APP_SETTINGS_TABS, SETTINGS_TABS, sessionlessTabs } from "@/components/panels/panel-model";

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

describe("Add Provider dialog (#2330)", () => {
  it("shows Provider, Name and Connect steps and validates a non-empty unique name", async () => {
    await renderDialog();
    expect(host.textContent).toContain("1 Provider");
    await click("Anthropic API");
    await click("Next");
    expect(host.textContent).toContain("2 Name");
    await fill("Name", "   ");
    await click("Next");
    expect(host.querySelector('[role="alert"]')?.textContent).toMatch(/name/i);
    await fill("Name", "Anthropic");
    await click("Next");
    expect(host.querySelector('[role="alert"]')?.textContent).toMatch(/already exists/i);
  });

  it("shows a read-only derived Id, helper copy, and optional description on the Name step", async () => {
    await renderDialog();
    await click("Custom Endpoint");
    await click("Next");
    await fill("Name", "Local Models");
    const id = document.querySelector<HTMLInputElement>('[aria-label="Id"]');
    expect(id?.value).toBe("local-models");
    expect(id?.readOnly).toBe(true);
    expect(host.textContent).toContain("Shown in the provider list and every model picker.");
    expect(host.textContent).toContain("Made from the name. Config files and the terminal use it.");
    expect(document.querySelector('[aria-label="Description"]')).toBeTruthy();
  });

  it("keeps Cancel on Provider only and marks completed steps with filled icons", async () => {
    await renderDialog();
    expect(buttonExists("Cancel")).toBe(true);
    await click("Custom Endpoint");
    await click("Next");
    expect(buttonExists("Cancel")).toBe(false);
    expect(host.querySelector('[aria-label="Add Provider steps"] [data-step-complete="true"]')).toBeTruthy();
  });

  it("saves a direct API key provider with the current provider kind", async () => {
    await renderDialog();
    await click("Anthropic API");
    await click("Next");
    await fill("Name", "Anthropic Two");
    await click("Next");
    await fill("API Key", "secret-key");
    await click("Check Connection");
    await click("Add Provider");
    expect(api.createProfile).toHaveBeenCalledWith({
      name: "Anthropic Two", provider: "anthropic", model: "claude-sonnet-5-5", api_key: "secret-key",
    });
  });

  it("supports the Anthropic server address and leaves unsupported key-source controls out", async () => {
    await renderDialog();
    await click("Anthropic API");
    await click("Next");
    await fill("Name", "Anthropic Local");
    await click("Next");
    expect(document.querySelector('[aria-label="Server Address"]')).toBeTruthy();
    expect(host.textContent).not.toContain("KOLLAB_ANTHROPIC_API_KEY");
    await fill("Server Address", "https://gateway.example/v1");
    await fill("API Key", "test-anthropic-key");
    await click("Check Connection");
    await click("Add Provider");
    expect(api.createProfile).toHaveBeenCalledWith(expect.objectContaining({
      name: "Anthropic Local", provider: "anthropic", model: "claude-sonnet-5-5", base_url: "https://gateway.example/v1",
    }));
    expect(api.createProfile).toHaveBeenCalledWith(expect.objectContaining({ api_key: "test-anthropic-key" }));
  });

  it("marks a successful connection with the filled status icon", async () => {
    api.checkProvider.mockResolvedValue({ success: true, message: "Endpoint is reachable.", models: ["qwen3-32b", "llama-3.3"] });
    await renderDialog();
    await click("Custom Endpoint");
    await click("Next");
    await click("Next");
    await fill("Base URL", "http://localhost:1234/v1");
    await click("Check Connection");
    const status = host.querySelector('[role="status"]');
    expect(status?.textContent).toContain("Connected · 2 models found");
    expect(status?.querySelector("svg")).toBeTruthy();
  });

  it("closes after a provider saves successfully", async () => {
    const onOpenChange = vi.fn();
    await renderDialog({ onOpenChange });
    await click("OpenAI API");
    await click("Next");
    await fill("Name", "New Provider");
    await click("Next");
    await fill("API Key", "test-key");
    api.checkProvider.mockResolvedValue({ success: true, message: "Connected", models: ["gpt-test"] });
    await click("Check Connection");
    await click("Add Provider");
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it("saves a harness using ACP and its selected adapter", async () => {
    await renderDialog();
    await click("Codex");
    await click("Next");
    await fill("Name", "Codex Work");
    await click("Next");
    await fill("Command", "codex-acp");
    await fill("Arguments", "--profile work");
    await click("Add Provider");
    expect(api.createProfile).toHaveBeenCalledWith({
      name: "Codex Work", provider: "acp", command: ["codex-acp", "--profile", "work"], env: {},
    });
  });

  it("starts the ChatGPT sign-in panel flow and cancels it when closed", async () => {
    const onOpenChange = vi.fn();
    await renderDialog({ onOpenChange });
    await click("ChatGPT");
    await click("Next");
    await fill("Name", "ChatGPT Plan");
    await click("Next");
    await click("Sign In With ChatGPT");
    expect(api.panelAction).toHaveBeenCalledWith("", "setup", "oauth_start", expect.anything());
    await click("Back");
    await click("Back");
    await click("Cancel");
    expect(api.panelAction).toHaveBeenCalledWith("", "setup", "oauth_cancel", { flow_id: "flow-1" });
  });

  it("saves the custom endpoint format, URL and optional key", async () => {
    await renderDialog();
    await click("Custom Endpoint");
    await click("Next");
    await fill("Name", "Local Models");
    await click("Next");
    await click("Anthropic Format");
    await fill("Base URL", "http://localhost:1234/v1");
    await fill("API Key", "local-secret");
    api.checkProvider.mockResolvedValue({ success: true, message: "Connected", models: ["qwen3-32b"] });
    await click("Check Connection");
    await click("Add Provider");
    expect(api.createProfile).toHaveBeenCalledWith({
      name: "Local Models", provider: "anthropic",
      model: "qwen3-32b", base_url: "http://localhost:1234/v1", api_key: "local-secret",
    });
  });

  it("sends OpenAI custom endpoints as a provider kind and base URL", async () => {
    await renderDialog();
    await click("Custom Endpoint");
    await click("Next");
    await fill("Name", "Local OpenAI Models");
    await click("Next");
    await fill("Base URL", "http://localhost:8000/v1");
    api.checkProvider.mockResolvedValue({ success: true, message: "Connected", models: ["qwen3-32b"] });
    await click("Check Connection");
    await click("Add Provider");
    expect(api.createProfile).toHaveBeenCalledWith({
      name: "Local OpenAI Models", provider: "custom", model: "qwen3-32b", base_url: "http://localhost:8000/v1",
    });
  });

  it("checks an unsaved custom endpoint, chooses the first found model, and saves it", async () => {
    api.checkProvider.mockResolvedValue({ success: true, message: "Connected", models: ["qwen3-32b", "llama-3.3"] });
    await renderDialog();
    await click("Custom Endpoint");
    await click("Next");
    await fill("Name", "Local Models");
    await click("Next");
    await fill("Base URL", "http://localhost:1234/v1");
    await click("Check Connection");
    expect(api.checkProvider).toHaveBeenCalledWith(expect.objectContaining({
      name: "Local Models", provider: "custom", base_url: "http://localhost:1234/v1",
    }));
    expect(api.createProfile).not.toHaveBeenCalled();
    expect(host.textContent).toContain("Connected · 2 models found");
    await click("Add Provider");
    expect(api.createProfile).toHaveBeenCalledWith(expect.objectContaining({ model: "qwen3-32b" }));
  });

  it("shows discovered models in a searchable, disabled catalog for custom and direct connections", async () => {
    api.checkProvider.mockResolvedValue({ success: true, message: "Connected", models: ["qwen3-32b", "llama-3.3"] });
    await renderDialog();
    await click("Custom Endpoint");
    await click("Next");
    await fill("Name", "Local Models");
    await click("Next");
    await fill("Base URL", "http://localhost:1234/v1");
    await click("Check Connection");
    expect(host.querySelector('[role="status"]')?.textContent).toContain("Connected · 2 models found");
    expect(host.querySelector('[aria-label="Search models"]')).toBeTruthy();
    expect(host.querySelectorAll('[data-model-row]')).toHaveLength(2);
    expect(host.querySelectorAll('[role="switch"]')).toHaveLength(2);
    expect([...host.querySelectorAll<HTMLButtonElement>("button")].filter((item) => /All On|All Off/.test(item.textContent ?? "")).every((item) => item.disabled)).toBe(true);
    expect(host.textContent).toContain("Choosing which models show: Not built yet.");
    await fill("Search models", "qwen");
    expect(host.querySelectorAll('[data-model-row]')).toHaveLength(1);
    expect(host.textContent).toContain("qwen3-32b");
    expect(host.textContent).not.toContain("llama-3.3");
  });

  it("scrolls connection success and failure results into view", async () => {
    const scrollIntoView = vi.fn();
    Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { configurable: true, value: scrollIntoView });
    await renderDialog();
    await click("Custom Endpoint");
    await click("Next");
    await click("Next");
    await fill("Base URL", "http://localhost:1234/v1");
    await click("Check Connection");
    expect(scrollIntoView).toHaveBeenCalled();

    scrollIntoView.mockClear();
    api.checkProvider.mockResolvedValue({ success: false, message: "Connection refused", models: [] });
    await click("Check Connection");
    expect(scrollIntoView).toHaveBeenCalled();
    expect(host.querySelector('[role="alert"]')?.textContent).toContain("Connection refused");
  });

  it("orders custom connection fields as format, URL, optional key, then results", async () => {
    await renderDialog();
    await click("Custom Endpoint");
    await click("Next");
    await click("Next");
    const connect = host.querySelector('[data-slot="dialog-content"]')!;
    const labels = [...connect.querySelectorAll("label")].map((label) => label.textContent?.trim());
    expect(labels.indexOf("API Format")).toBeLessThan(labels.indexOf("Base URL"));
    expect(labels.indexOf("Base URL")).toBeLessThan(labels.indexOf("API Key (Optional)"));
  });

  it("orders direct API credentials before the server address and keeps custom URL first", async () => {
    await renderDialog();
    await click("Anthropic API");
    await click("Next");
    await click("Next");
    let labels = [...host.querySelectorAll('[data-slot="dialog-content"] label')]
      .map((label) => label.textContent?.trim());
    expect(labels.indexOf("API Key")).toBeLessThan(labels.indexOf("Server Address"));

    await click("Back");
    await click("Back");
    await click("Custom Endpoint");
    await click("Next");
    await click("Next");
    labels = [...host.querySelectorAll('[data-slot="dialog-content"] label')]
      .map((label) => label.textContent?.trim());
    expect(labels.indexOf("Base URL")).toBeLessThan(labels.indexOf("API Key (Optional)"));
  });

  it("uses the approved dialog width and step heights with 520px field reading widths", async () => {
    await renderDialog();
    const dialog = host.querySelector('[data-slot="dialog-content"]')!;
    expect(dialog.className).toContain("w-[min(760px,calc(100vw-2rem))]");
    expect(dialog.className).toContain("h-[640px]");
    await click("Custom Endpoint");
    await click("Next");
    expect(host.querySelector('[aria-label="Name"]')?.parentElement?.className).toContain("max-w-[520px]");
    await click("Next");
    expect(dialog.className).toContain("h-[760px]");
    expect(host.querySelector('[aria-label="Base URL"]')?.parentElement?.className).toContain("max-w-[520px]");
  });

  it("gives editable fields coarse-pointer height and anchors footer actions to opposite edges", async () => {
    await renderDialog();
    await click("Custom Endpoint");
    await click("Next");
    expect(host.querySelector<HTMLInputElement>('[aria-label="Name"]')?.className).toContain("pointer-coarse:min-h-11");
    expect(host.querySelector<HTMLInputElement>('[aria-label="Description"]')?.className).toContain("pointer-coarse:min-h-11");
    await click("Next");
    expect(host.querySelector<HTMLInputElement>('[aria-label="Base URL"]')?.className).toContain("pointer-coarse:min-h-11");
    expect(host.querySelector<HTMLInputElement>('[aria-label="API Key"]')?.className).toContain("pointer-coarse:min-h-11");
    expect(host.querySelector('[data-slot="dialog-footer"]')?.className).toContain("sm:justify-between");
  });

  it("shows the real connection error and permits typing a model when discovery is empty", async () => {
    api.checkProvider.mockResolvedValue({ success: false, message: "Connection refused", models: [] });
    await renderDialog();
    await click("Custom Endpoint");
    await click("Next");
    await fill("Name", "Offline Endpoint");
    await click("Next");
    await fill("Base URL", "http://127.0.0.1:9/v1");
    await click("Check Connection");
    expect(host.querySelector('[role="alert"]')?.textContent).toContain("Connection refused");
    expect(host.textContent).not.toContain("No models found. Enter a model name to continue.");
    await fill("Model", "my-local-model");
    expect(host.textContent).not.toContain("No models found. Enter a model name to continue.");
    await click("Add Provider");
    expect(api.createProfile).toHaveBeenCalledWith(expect.objectContaining({ model: "my-local-model" }));
  });

  it("shows the discovered catalog in the dialog without a model selector", async () => {
    api.checkProvider.mockResolvedValue({ success: true, message: "Connected", models: ["qwen3-32b", "llama-3.3"] });
    await renderDialog();
    const dialog = host.querySelector('[data-slot="dialog-content"]');
    expect(dialog?.className).toContain("h-[640px]");
    await click("Custom Endpoint");
    await click("Next");
    await click("Next");
    await fill("Base URL", "http://localhost:1234/v1");
    await click("Check Connection");
    expect(host.querySelector('[data-model-catalog]')).toBeTruthy();
    expect(host.querySelector('[aria-label="Model"]')).toBeNull();
    expect(host.querySelector('[data-slot="dialog-content"]')?.className).toContain("h-[640px]");
  });

  it("shows the approved disabled harness and API-provider placeholders", async () => {
    await renderDialog();
    for (const label of ["OpenCode", "Antigravity CLI", "More API providers: Groq, DeepSeek, Mistral, xAI, Together..."]) {
      expect(host.textContent).toContain(label);
    }
    for (const title of ["OpenCode", "Antigravity CLI"]) {
      const tile = [...host.querySelectorAll<HTMLButtonElement>("button")].find((item) => item.textContent?.includes(title));
      expect(tile?.disabled).toBe(true);
    }
    expect(host.textContent).toContain("Not built yet");
    const more = host.querySelector('[aria-disabled="true"]');
    expect(more?.className).toContain("w-full");
    expect(more?.textContent).toContain("More API providers:");
    expect(more?.textContent).toContain("Not built yet");
  });

  it("shows connection discovery guidance only after a successful empty result", async () => {
    api.checkProvider.mockResolvedValue({ success: false, message: "Connection refused", models: [] });
    await renderDialog();
    await click("Custom Endpoint");
    await click("Next");
    await fill("Name", "Offline Endpoint");
    await click("Next");
    await fill("Base URL", "http://127.0.0.1:9/v1");
    await click("Check Connection");
    expect(host.querySelector('[role="alert"]')?.textContent).toContain("Connection refused");
    expect(host.textContent).not.toContain("No models found. Enter a model name to continue.");
  });

  it("renders environment variables as named masked rows and preserves saved values in edit mode", async () => {
    await renderDialog();
    await click("Codex");
    await click("Next");
    await fill("Name", "Runner");
    await click("Next");
    expect(host.querySelector('[aria-label="Environment Variables"]')).toBeNull();
    expect(host.textContent).toContain("Add Variable");

    await renderDialog({ profile: { name: "Runner", provider: "acp", acp_command: ["runner"], env_keys: ["TOKEN"] }, initialStep: "connect" });
    const token = [...host.querySelectorAll<HTMLInputElement>("input")].find((item) => item.value === "TOKEN");
    expect(token).toBeTruthy();
    expect(host.textContent).toContain("Leave blank to keep the saved values");
    await click("Remove environment variable 1");
    await click("Save Provider");
    expect(api.updateProfile).toHaveBeenCalledWith("Runner", expect.objectContaining({ env_remove: ["TOKEN"] }));
  });

  it("keeps saved environment names fully readable and selectable above their phone controls", async () => {
    await renderDialog({
      profile: {
        name: "Runner", provider: "acp", acp_command: ["runner"],
        env_keys: ["CAPTURE_LONG_ALPHA_TOKEN", "CAPTURE_LONG_BETA_TOKEN"],
      },
      initialStep: "connect",
    });
    for (const name of ["CAPTURE_LONG_ALPHA_TOKEN", "CAPTURE_LONG_BETA_TOKEN"]) {
      const visibleName = [...host.querySelectorAll<HTMLElement>("[data-environment-name]")]
        .find((item) => item.textContent === name);
      expect(visibleName).toBeTruthy();
      expect(visibleName?.className).toMatch(/select-text/);
      expect(visibleName?.className).toMatch(/break-all/);
    }
    const rows = [...host.querySelectorAll<HTMLElement>("[data-environment-row]")];
    expect(rows).toHaveLength(2);
    for (const row of rows) {
      expect(row.querySelector("[data-environment-name]")).toBeTruthy();
      expect(row.querySelector('[aria-label^="Environment value "]')).toBeTruthy();
      expect(row.querySelector('[aria-label^="Remove environment variable "]')).toBeTruthy();
      expect(row.className).toContain("grid-cols-1");
    }
  });

  it("uses provider-specific connection copy and full-width fields on the Name step", async () => {
    await renderDialog();
    await click("Custom Endpoint");
    await click("Next");
    expect(host.querySelector('[aria-label="Id"]')?.className).toMatch(/font-mono/);
    expect(host.querySelector('[aria-label="Id"]')?.className).toMatch(/text-muted-foreground/);
    expect(host.textContent).toContain("Direct Connection");
    await fill("Name", "Local Models");
    await click("Next");
    expect(host.textContent).toContain("Custom Endpoint");
    expect(host.textContent).toContain("Any server that speaks the OpenAI or Anthropic API.");
    const formats = [...host.querySelectorAll('[aria-label="API Format"] > *')];
    expect(formats.map((item) => item.className.match(/text-sm|text-base/)?.[0])).toEqual(["text-sm", "text-sm"]);
    expect(formats.every((item) => item.className.includes("min-h-11"))).toBe(true);
  });

  function buttonExists(label: string) {
    return [...document.querySelectorAll<HTMLButtonElement>("button")].some((item) => item.textContent?.trim() === label);
  }

  it("creates the first Profile from the chosen model when catalog refresh fails", async () => {
    api.checkProvider.mockResolvedValue({ success: false, message: "Connection refused", models: [] });
    api.listModelChoices.mockRejectedValueOnce(new Error("catalog unavailable"));
    api.createLoadout.mockResolvedValue({ name: "offline-model" });
    await renderDialog({ profiles: [] });
    await click("Custom Endpoint");
    await click("Next");
    await fill("Name", "Offline Endpoint");
    await click("Next");
    await fill("Base URL", "http://127.0.0.1:9/v1");
    await click("Check Connection");
    await fill("Model", "offline-model");
    await click("Add Provider");
    expect(api.createProfile).toHaveBeenCalledWith(expect.objectContaining({ model: "offline-model" }));
    expect(api.createLoadout).toHaveBeenCalledWith({
      name: "offline-model", provider_profile: "Offline Endpoint", model: "offline-model",
    });
    expect(api.putJobs).toHaveBeenCalledWith({ default: { use: "offline-model" } });
  });

  it("shows the returned ACP command and arguments in provider details", async () => {
    api.listProfiles.mockResolvedValue({ profiles: [
      { name: "Codex Work", provider: "acp", acp_command: ["codex-acp", "--profile", "work", "--token", "••••••••"] },
    ], providers: [] });
    await act(async () => root.render(<Providers api={api as unknown as EngineApi} />));
    await act(async () => {});
    await click("Codex Work");
    expect(host.textContent).toContain("codex-acp");
    expect(host.textContent).toContain("--profile");
    expect(host.textContent).toContain("work");
    expect(host.textContent).toContain("••••••••");
    expect(host.textContent).not.toContain("Not Shown");
  });

  it("edits a local ACP command with its returned argument list", async () => {
    api.listProfiles.mockResolvedValue({ profiles: [
      { name: "Runner", provider: "acp", acp_command: ["runner", "--mode", "stable", "--token", "••••••••"], acp_adapter: "runner" },
    ], providers: [] });
    await act(async () => root.render(<Providers api={api as unknown as EngineApi} />));
    await act(async () => {});
    await click("Runner");
    await click("Edit");
    await click("Next");
    await fill("Arguments", "--mode review --token ••••••••");
    await click("Save Provider");
    expect(api.updateProfile).toHaveBeenCalledWith("Runner", {
      command: ["runner", "--mode", "review", "--token", "••••••••"],
    });
  });

  it("creates and defaults the first Profile after the first provider", async () => {
    api.listProfiles.mockResolvedValue({ profiles: [], providers: [] });
    await renderDialog({ profiles: [] });
    await click("Anthropic API");
    await click("Next");
    await fill("Name", "New Provider");
    await click("Next");
    await fill("API Key", "secret-key");
    await click("Check Connection");
    await click("Add Provider");
    expect(api.createLoadout).toHaveBeenCalledWith(expect.objectContaining({
      name: "claude-sonnet-5-5", provider_profile: "New Provider", model: "claude-sonnet-5-5",
    }));
    expect(api.putJobs).toHaveBeenCalledWith({ default: { use: "claude-sonnet-5-5" } });
  });

  it("creates the first Profile from a harness default model", async () => {
    api.createLoadout.mockResolvedValue({ name: "gpt-5" });
    api.listModelChoices.mockResolvedValue({ choices: [
      { profile: "Codex Work", provider: "acp", model: "gpt-5", effort: "" },
    ] });
    api.checkProvider.mockResolvedValue({ success: true, message: "Harness connected", models: ["gpt-5"] });
    await renderDialog({ profiles: [] });
    await click("Codex");
    await click("Next");
    await fill("Name", "Codex Work");
    await click("Next");
    await click("Add Provider");
    expect(api.createLoadout).toHaveBeenCalledWith(expect.objectContaining({
      name: "gpt-5", provider_profile: "Codex Work", model: "gpt-5",
    }));
    expect(api.putJobs).toHaveBeenCalledWith({ default: { use: "gpt-5" } });
  });

  it("edits an existing provider through updateProfile", async () => {
    await act(async () => root.render(<Providers api={api as unknown as EngineApi} />));
    await act(async () => {});
    await click("Anthropic");
    await click("Edit");
    expect(host.textContent).toContain("2 Name");
    await fill("Name", "Anthropic Renamed");
    await click("Next");
    await fill("API Key", "replacement-key");
    await click("Save Provider");
    expect(api.updateProfile).toHaveBeenCalledWith("Anthropic", {
      new_name: "Anthropic Renamed", api_key: "replacement-key",
    });
  });

  it.each([
    "https://api.anthropic.com.attacker.test/v1",
    "https://attacker.test/api.anthropic.com/v1",
    "https://api.anthropic.com@attacker.test/v1",
  ])("keeps an Anthropic lookalike endpoint in Custom Endpoint mode: %s", async (base_url) => {
    await renderDialog({
      profile: {
        name: "Gateway",
        provider: "anthropic",
        model: "claude-test",
        base_url,
      },
      initialStep: "provider",
    });

    const custom = [...host.querySelectorAll<HTMLButtonElement>("button")]
      .find((item) => item.textContent?.includes("Custom Endpoint"));
    expect(custom?.getAttribute("aria-pressed")).toBe("true");
  });

  it("checks a saved provider and displays the discovered model count", async () => {
    api.listModelChoices.mockResolvedValue({ choices: [
      { profile: "Anthropic Two", provider: "anthropic", model: "claude-sonnet-5-5", effort: "" },
    ] });
    await renderDialog();
    await click("Anthropic API");
    await click("Next");
    await fill("Name", "Anthropic Two");
    await click("Next");
    await fill("API Key", "secret-key");
    await click("Check Connection");
    expect(api.checkProvider).toHaveBeenCalledOnce();
    expect(api.createProfile).not.toHaveBeenCalled();
    expect(host.textContent).toContain("Connected");
  });

  it("opens Add Provider from Providers and retires the old Settings areas", async () => {
    await act(async () => root.render(
      <Providers api={api as unknown as EngineApi} />,
    ));
    await act(async () => {});
    await click("Add Provider");
    expect(host.textContent).toContain("1 Provider");
    expect(APP_SETTINGS_TABS.some(({ id }) => id === "loadouts" || id === "model" || id === "setup")).toBe(false);
    expect(SETTINGS_TABS.map(({ id }) => id)).toContain("providers");
    expect(sessionlessTabs(false)).toContain("providers");
    expect(sessionlessTabs(false)).not.toContain("setup");
  });

  it("keeps harness choices in the approved order", async () => {
    await renderDialog();
    const labels = [...host.querySelectorAll("section")]
      .find((section) => section.textContent?.includes("Harnesses"))
      ?.querySelectorAll("button");
    expect([...labels ?? []].map((item) => item.querySelector("span")?.textContent?.trim()))
      .toEqual(["Claude Code", "Codex", "OpenCode", "Antigravity CLI", "Local ACP Command"]);
  });

  it("validates an empty ACP command before checking and focuses the field", async () => {
    await renderDialog();
    await click("Codex");
    await click("Next");
    await click("Next");
    await fill("Command", "");
    await click("Check Connection");
    expect(api.checkProvider).not.toHaveBeenCalled();
    expect(host.textContent).toContain("Enter an ACP command.");
    expect(document.activeElement).toBe(document.querySelector('[aria-label="Command"]'));
  });

  it.each([
    ["zero models", { success: true, message: "Connected", models: [] }, "Connected · 0 models found"],
    ["failed check", { success: false, message: "Connection failed", models: [] }, "Connection failed"],
  ])("keeps the model recovery field with the %s result and blocks saving until filled", async (_case, result, message) => {
    api.checkProvider.mockResolvedValue(result);
    await renderDialog();
    await click("Custom Endpoint");
    await click("Next");
    await click("Next");
    await fill("Base URL", "http://localhost:1234/v1");
    await click("Check Connection");
    expect(host.textContent).toContain(message);
    const model = document.querySelector<HTMLInputElement>('[aria-label="Model"]');
    expect(model).toBeTruthy();
    expect(HTMLElement.prototype.scrollIntoView).toHaveBeenCalled();
    expect(document.activeElement).toBe(model);
    const recovery = host.querySelector<HTMLElement>("[data-recovery-group]");
    expect(recovery).toBeTruthy();
    expect(recovery?.contains(model)).toBe(true);
    expect(recovery?.textContent).toContain(message);
    expect(recovery?.textContent).toContain("Enter a model name to continue");
    expect(HTMLElement.prototype.scrollIntoView).toHaveBeenCalledWith({ block: "nearest" });
    const add = [...host.querySelectorAll<HTMLButtonElement>("button")].find((item) => item.textContent?.trim() === "Add Provider");
    expect(add?.disabled).toBe(true);
    await fill("Model", "manual-model");
    expect(add?.disabled).toBe(false);
  });

  it("shows and copies an install command returned for a missing harness adapter", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText } });
    const installCommand = "npm install --prefix ~/.local/share/kollab/acp-adapters/codex-2.5.0 --no-save @agentclientprotocol/codex-acp@2.5.0";
    api.checkProvider.mockResolvedValue({ success: false, message: "Command not found", models: [], install_command: installCommand });
    await renderDialog();
    await click("Codex");
    await click("Next");
    await click("Next");
    await click("Check Connection");
    const recovery = host.querySelector<HTMLElement>("[data-recovery-group]");
    expect(recovery?.querySelector('[role="alert"]')?.textContent).toContain("Command not found");
    expect(recovery?.querySelector('[aria-label="Install Command"]')).toBeTruthy();
    expect(recovery?.querySelector("button")?.textContent).toContain("Copy");
    expect(host.textContent).toContain("Install Command");
    expect(host.textContent).toContain("Shown when the command is not found on this computer.");
    expect(host.textContent).toContain(installCommand);
    await click("Copy");
    expect(writeText).toHaveBeenCalledWith(installCommand);
  });

  it("reports a harness handshake without claiming that model discovery ran", async () => {
    api.checkProvider.mockResolvedValue({ success: true, message: "ACP adapter connected.", models: [] });
    await renderDialog();
    await click("Codex");
    await click("Next");
    await click("Next");
    await click("Check Connection");
    expect(host.querySelector('[role="status"]')?.textContent).toBe("ACP adapter connected.");
    expect(host.textContent).not.toContain("0 models found");
  });

  it("caps only credential fields at 520px and lets harness fields use the full Connect width", async () => {
    const capped = (selector: string) => {
      let node = host.querySelector(selector)?.parentElement ?? null;
      while (node && node.getAttribute("data-slot") !== "dialog-content") {
        if (node.className.includes("max-w-[520px]")) return true;
        node = node.parentElement;
      }
      return false;
    };
    await renderDialog();
    await click("Codex");
    await click("Next");
    await click("Next");
    expect(capped('[aria-label="Command"]')).toBe(false);
    await click("Back");
    await click("Back");
    await click("Anthropic API");
    await click("Next");
    await click("Next");
    expect(capped('[aria-label="API Key"]')).toBe(true);
    expect(capped('[aria-label="Server Address"]')).toBe(true);
  });
});
