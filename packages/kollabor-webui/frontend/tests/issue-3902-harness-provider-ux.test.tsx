// @vitest-environment jsdom
import { act, type HTMLAttributes, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { EngineApi, Profile } from "@/api";
import { AddProviderDialog } from "@/components/panels/AddProviderDialog";
import { Providers } from "@/components/panels/Providers";
import { TooltipProvider } from "@/components/ui/tooltip";

vi.mock("@/components/ui/dialog", async () => {
  const React = await import("react");
  const block = ({ children, ...props }: HTMLAttributes<HTMLDivElement>) =>
    React.createElement("div", props, children);
  return {
    Dialog: ({ open, children }: { open?: boolean; children?: ReactNode }) =>
      open ? React.createElement("div", null, children) : null,
    DialogContent: block,
    DialogDescription: block,
    DialogFooter: block,
    DialogHeader: block,
    DialogTitle: ({ children }: { children?: ReactNode }) => React.createElement("h2", null, children),
  };
});
vi.mock("@/components/ui/hover-help", () => ({ HoverHelp: ({ children }: { children: ReactNode }) => children }));

const MASK = "••••••••";
const fakeHarness: Profile = {
  name: "Disposable Harness",
  provider: "acp",
  model: "",
  acp_command: [MASK],
  acp_adapter: "opencode",
  env_keys: ["EXAMPLE_TOKEN"],
};
const emptyJobs = {
  default: { use: "", fallback: "" },
  voice: { use: "", fallback: "" },
  utility: { use: "", fallback: "" },
};

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => { resolve = done; });
  return { promise, resolve };
}

function makeApi(profiles: Profile[] = [fakeHarness]) {
  return {
    listProfiles: vi.fn().mockResolvedValue({ profiles }),
    listModelChoices: vi.fn().mockResolvedValue({ choices: [] }),
    listLoadouts: vi.fn().mockResolvedValue({ loadouts: [] }),
    getJobs: vi.fn().mockResolvedValue(structuredClone(emptyJobs)),
    testProfile: vi.fn().mockResolvedValue({ success: true, message: "Disposable check passed." }),
    checkProvider: vi.fn().mockResolvedValue({ success: true, message: "Disposable check passed.", models: [] }),
    updateProfile: vi.fn().mockResolvedValue(fakeHarness),
    createProfile: vi.fn().mockResolvedValue(fakeHarness),
    createLoadout: vi.fn().mockResolvedValue({ name: "Disposable" }),
  };
}

let host: HTMLDivElement;
let root: Root;

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { configurable: true, value: vi.fn() });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.restoreAllMocks();
});

function findButton(text: string) {
  return [...host.querySelectorAll<HTMLButtonElement>("button")].find((button) =>
    button.textContent?.trim() === text,
  );
}

async function click(text: string) {
  const button = findButton(text);
  if (!button) throw new Error(`Missing button: ${text}`);
  await act(async () => button.click());
}

async function fill(label: string, value: string) {
  const input = host.querySelector<HTMLInputElement>(`[aria-label="${label}"]`);
  if (!input) throw new Error(`Missing input: ${label}`);
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set?.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.dispatchEvent(new Event("change", { bubbles: true }));
  });
}

async function renderDialog(api: ReturnType<typeof makeApi>, profile = fakeHarness, open = true, onOpenChange = vi.fn()) {
  await act(async () => root.render(
    <AddProviderDialog
      api={api as unknown as EngineApi}
      profiles={[profile]}
      open={open}
      profile={profile}
      initialStep="connect"
      onOpenChange={onOpenChange}
      onSaved={() => {}}
    />,
  ));
  return onOpenChange;
}

async function renderProviders(api: ReturnType<typeof makeApi>) {
  await act(async () => root.render(
    <TooltipProvider><Providers api={api as unknown as EngineApi} /></TooltipProvider>,
  ));
  await act(async () => {});
}

describe("harness provider UX (#3902)", () => {
  it("shows a known safe adapter while preserving the redacted saved command on edit", async () => {
    const api = makeApi();
    await renderDialog(api);

    expect(host.querySelector('[data-step="connect"]')).toBeTruthy();
    expect(host.textContent).toContain("opencode");
    expect(host.querySelector('[aria-label="Command"]')).toBeNull();
    expect(host.textContent).not.toContain(MASK);

    await click("Save Provider");
    const update = api.updateProfile.mock.calls[0]?.[1] as Record<string, unknown> | undefined;
    expect(update).toBeTruthy();
    expect(update).not.toHaveProperty("command");
    expect(update).not.toHaveProperty("env");
  });

  it("removes a write-only environment value by name without writing the redacted command", async () => {
    const api = makeApi();
    await renderDialog(api);

    const remove = host.querySelector<HTMLButtonElement>('[aria-label="Remove environment variable 1"]');
    expect(remove).toBeTruthy();
    await act(async () => remove!.click());
    await click("Save Provider");

    const update = api.updateProfile.mock.calls[0]?.[1] as Record<string, unknown> | undefined;
    expect(update).toHaveProperty("env_remove", ["EXAMPLE_TOKEN"]);
    expect(update).not.toHaveProperty("command");
  });


  it("keeps the opaque command when the current harness tile is selected again", async () => {
    const api = makeApi();
    await renderDialog(api);
    await click("Back");
    await click("Change Harness");
    const current = host.querySelector<HTMLButtonElement>('button[aria-pressed="true"]');
    expect(current?.textContent).toContain("OpenCode");
    await act(async () => current!.click());
    await click("Next");
    await click("Next");
    expect(host.querySelector('[aria-label="Command"]')).toBeNull();
    await click("Save Provider");
    expect(api.updateProfile.mock.calls[0]?.[1]).not.toHaveProperty("command");
  });

  it("clears connection success when command, args or environment change", async () => {
    const api = makeApi();
    await renderDialog(api);
    await click("Replace Command and Arguments");
    await fill("Command", "disposable-runner");
    await fill("Arguments", "--safe-mode");
    const checked = async () => {
      await click("Check Connection");
      expect(host.textContent).toContain("Disposable check passed.");
    };
    await checked();
    await fill("Command", "disposable-runner-two");
    expect(host.textContent).not.toContain("Disposable check passed.");
    await checked();
    await fill("Arguments", "--other-mode");
    expect(host.textContent).not.toContain("Disposable check passed.");
    await checked();
    await fill("Environment value 1", "fake-new-value");
    expect(host.textContent).not.toContain("Disposable check passed.");
    await checked();
    await click("Add Variable");
    expect(host.textContent).not.toContain("Disposable check passed.");
    await checked();
    await fill("Environment name 2", "OTHER_SYNTHETIC");
    expect(host.textContent).not.toContain("Disposable check passed.");
    await checked();
    const remove = host.querySelector<HTMLButtonElement>('[aria-label="Remove environment variable 1"]');
    await act(async () => remove!.click());
    expect(host.textContent).not.toContain("Disposable check passed.");
  });

  it("writes a replacement command only after the user explicitly replaces it", async () => {
    const api = makeApi();
    await renderDialog(api);

    await click("Replace Command and Arguments");
    await fill("Command", "disposable-runner");
    await fill("Arguments", "--safe-mode");
    await click("Save Provider");

    expect(api.updateProfile).toHaveBeenCalledWith("Disposable Harness", expect.objectContaining({
      command: ["disposable-runner", "--safe-mode"],
    }));
  });

  it("shows check progress immediately, ignores duplicate clicks, and reports the result", async () => {
    const api = makeApi();
    const check = deferred<{ success: boolean; message: string; models: string[] }>();
    api.checkProvider.mockReturnValue(check.promise);
    await renderDialog(api);

    const button = findButton("Check Connection");
    expect(button).toBeTruthy();
    await act(async () => {
      button!.click();
      button!.click();
    });
    expect(api.checkProvider).toHaveBeenCalledTimes(1);
    expect(host.querySelector('[role="status"]')?.textContent).toContain("Checking connection");
    expect(api.checkProvider).toHaveBeenCalledWith(expect.objectContaining({
      profile_name: "Disposable Harness",
      command: [MASK],
    }));

    await act(async () => check.resolve({ success: true, message: "", models: [] }));
    expect(host.querySelector('[role="status"]')?.textContent).toContain("Connection succeeded.");
  });

  it("ignores a pending result after Cancel and reopen for another fake harness", async () => {
    const api = makeApi();
    const check = deferred<{ success: boolean; message: string; models: string[] }>();
    api.checkProvider.mockReturnValue(check.promise);
    const onOpenChange = vi.fn();
    await renderDialog(api, fakeHarness, true, onOpenChange);
    await click("Check Connection");
    expect(host.querySelector('[role="status"]')?.textContent).toContain("Checking connection");

    await click("Cancel");
    const other: Profile = { name: "Other Harness", provider: "acp", acp_command: [MASK], acp_adapter: "codex-acp" };
    await act(async () => root.render(
      <AddProviderDialog api={api as unknown as EngineApi} profiles={[other]} open={false} profile={other} initialStep="connect" onOpenChange={() => {}} onSaved={() => {}} />,
    ));
    await act(async () => root.render(
      <AddProviderDialog api={api as unknown as EngineApi} profiles={[other]} open profile={other} initialStep="connect" onOpenChange={() => {}} onSaved={() => {}} />,
    ));
    await act(async () => check.resolve({ success: true, message: "Old harness result.", models: [] }));

    expect(onOpenChange).toHaveBeenCalledWith(false);
    expect(host.textContent).toContain("Other Harness");
    expect(host.textContent).not.toContain("Old harness result.");
  });


  it("routes edit, Change Harness, Back, and Cancel without changing the selected provider", async () => {
    const api = makeApi();
    await renderProviders(api);
    await click("Edit");

    expect(host.querySelector('[data-step="connect"]')).toBeTruthy();
    await click("Back");
    expect(host.querySelector('[data-step="name"]')).toBeTruthy();
    await click("Change Harness");
    expect(host.querySelector('[data-step="provider"]')).toBeTruthy();
    await click("Back");
    expect(host.querySelector('[data-step="name"]')).toBeTruthy();
    await click("Cancel");

    expect(api.updateProfile).not.toHaveBeenCalled();
    expect(host.textContent).toContain("Disposable Harness");
  });

  it("keeps a completed result pinned to its provider while another check is pending", async () => {
    const alpha: Profile = { name: "Alpha", provider: "acp", acp_command: [MASK], acp_adapter: "opencode" };
    const beta: Profile = { name: "Beta", provider: "acp", acp_command: [MASK], acp_adapter: "codex-acp" };
    const api = makeApi([alpha, beta]);
    const alphaCheck = deferred<{ success: boolean; message: string; profile: string }>();
    const betaCheck = deferred<{ success: boolean; message: string; profile: string }>();
    api.testProfile.mockImplementation((name: string) => name === "Alpha" ? alphaCheck.promise : betaCheck.promise);
    await renderProviders(api);

    const firstButton = findButton("Check Connection");
    expect(firstButton).toBeTruthy();
    await act(async () => {
      firstButton!.click();
      firstButton!.click();
    });
    expect(api.testProfile).toHaveBeenCalledTimes(1);

    const betaButton = [...host.querySelectorAll<HTMLButtonElement>("button")].find((button) =>
      button.textContent?.trim().startsWith("Beta"),
    );
    expect(betaButton).toBeTruthy();
    await act(async () => betaButton!.click());
    await click("Check Connection");
    expect(api.testProfile).toHaveBeenCalledTimes(2);
    expect(host.querySelector('[role="status"]')?.textContent).toContain("Checking connection");

    await act(async () => alphaCheck.resolve({ success: true, profile: "Alpha", message: "Alpha finished late." }));
    expect(host.textContent).not.toContain("Alpha finished late.");
    expect(host.querySelector('[role="status"]')?.textContent).toContain("Checking connection");

    await act(async () => betaCheck.resolve({ success: false, profile: "Beta", message: "Beta failed safely." }));
    expect(host.querySelector('[role="alert"]')?.textContent).toContain("Beta failed safely.");
    expect(host.textContent).not.toContain("Alpha finished late.");
  });

  it("shows a successful check before the model catalog request finishes", async () => {
    const api = makeApi();
    const check = deferred<{ success: boolean; profile: string; message: string }>();
    const catalog = deferred<{ choices: [] }>();
    api.testProfile.mockReturnValue(check.promise);
    api.listModelChoices.mockResolvedValueOnce({ choices: [] }).mockReturnValueOnce(catalog.promise);
    await renderProviders(api);

    await click("Check Connection");
    await act(async () => check.resolve({ success: true, profile: fakeHarness.name, message: "Connected; catalog delayed." }));

    expect(host.querySelector('[role="status"]')?.textContent).toContain("Connected; catalog delayed.");
    expect(api.listModelChoices).toHaveBeenCalledTimes(2);
    await act(async () => catalog.resolve({ choices: [] }));
  });

  it("shows the result of a check in the provider's own panel, scrolls to it, and marks a failure", async () => {
    const api = makeApi();
    api.testProfile.mockResolvedValue({ success: false, message: "The harness did not answer." });
    await renderProviders(api);
    const scroll = vi.mocked(HTMLElement.prototype.scrollIntoView);
    scroll.mockClear();
    await click("Check Connection");
    const panel = host.querySelector('[aria-label="Disposable Harness Provider Details"]');
    const alert = panel?.querySelector('[role="alert"]');
    expect(alert?.textContent).toBe("The harness did not answer.");
    expect(alert?.className).toContain("text-destructive");
    expect(scroll.mock.contexts).toContain(alert);
    expect(host.querySelectorAll('[role="alert"]')).toHaveLength(1);
  });
});
