// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { EngineApi } from "@/api";
import { Providers } from "@/components/panels/Providers";
import { TooltipProvider } from "@/components/ui/tooltip";

const profiles = [
  { name: "Anthropic API", provider: "anthropic", model: "claude-sonnet-5-5", api_key_set: true },
];
const loadouts = [
  { name: "Sonnet High", provider_profile: "Anthropic API", model: "claude-sonnet-5-5", effort: "high" },
];
const emptyJobs = {
  default: { use: "", fallback: "" },
  voice: { use: "", fallback: "" },
  utility: { use: "", fallback: "" },
};

function freshApi() {
  return {
    listProfiles: vi.fn(async () => ({ profiles, active: "Anthropic API" })),
    listLoadouts: vi.fn(async () => ({ loadouts, count: loadouts.length })),
    getJobs: vi.fn(async () => emptyJobs),
    putJobs: vi.fn(async (_body: unknown) => emptyJobs),
    listModelChoices: vi.fn(async () => ({ choices: [] })),
    testProfile: vi.fn(async () => ({ success: true, message: "" })),
    deleteProfile: vi.fn(async (_name: string) => ({ deleted: "" })),
    createLoadout: vi.fn(async (_body: unknown) => loadouts[0]),
    updateLoadout: vi.fn(async (_name: string, _body: unknown) => loadouts[0]),
    deleteLoadout: vi.fn(async (_name: string) => ({ deleted: "", cleared: [] })),
  };
}

let host: HTMLDivElement;
let root: Root;
let api: ReturnType<typeof freshApi>;

async function render() {
  await act(async () => {
    root.render(<TooltipProvider><Providers api={api as unknown as EngineApi} /></TooltipProvider>);
  });
  await act(async () => {});
}

async function editSonnetHigh() {
  const row = document.querySelector<HTMLElement>('[data-testid="profile-job-row"]');
  const edit = [...(row?.querySelectorAll<HTMLButtonElement>("button") ?? [])]
    .find((item) => item.textContent?.trim() === "Edit");
  if (!edit) throw new Error("Missing Edit button for Sonnet High");
  await act(async () => edit.click());
}

async function setProfileName(value: string) {
  const field = document.querySelector<HTMLInputElement>('[aria-label="Profile Name"]');
  if (!field) throw new Error("Missing Profile Name input");
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set?.call(field, value);
    field.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

async function saveProfile() {
  const save = [...document.querySelectorAll<HTMLButtonElement>("button")]
    .find((item) => item.textContent?.trim() === "Save Profile");
  if (!save) throw new Error("Missing Save Profile button");
  await act(async () => save.click());
  await act(async () => {});
}

beforeEach(() => {
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
  api = freshApi();
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});

describe("Edit Profile can rename a Profile (#2663)", () => {
  it("enables the Profile Name field when a Profile is being edited", async () => {
    await render();
    await editSonnetHigh();

    const field = document.querySelector<HTMLInputElement>('[aria-label="Profile Name"]');
    expect(field?.disabled).toBe(false);
  });

  it("sends new_name when the name changed", async () => {
    await render();
    await editSonnetHigh();
    await setProfileName("Sonnet Renamed");
    await saveProfile();

    expect(api.updateLoadout).toHaveBeenCalledWith("Sonnet High", {
      provider_profile: "Anthropic API",
      model: "claude-sonnet-5-5",
      effort: "high",
      new_name: "Sonnet Renamed",
    });
  });

  it("does not send new_name when the name did not change", async () => {
    await render();
    await editSonnetHigh();
    await saveProfile();

    expect(api.updateLoadout).toHaveBeenCalledTimes(1);
    expect(api.updateLoadout.mock.calls[0][1]).not.toHaveProperty("new_name");
  });
});
