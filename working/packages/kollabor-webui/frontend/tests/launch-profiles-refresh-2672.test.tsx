// @vitest-environment jsdom
import { act, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { EngineApi } from "@/api";
import { AgentLibrary } from "@/components/agents/AgentLibrary";
import { Providers } from "@/components/panels/Providers";
import { TooltipProvider } from "@/components/ui/tooltip";
import app from "../src/App.tsx?raw";
import panelHost from "../src/components/panels/PanelHost.tsx?raw";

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
const crew = { name: "crew", source: "user", description: "", members: [] };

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
    listRosters: vi.fn(async (_folder: string) => ({ rosters: [], problems: [] })),
    listTeams: vi.fn(async (_folder: string) => ({ teams: [crew], problems: [] })),
    listWorkspaces: vi.fn(async () => ({ home: { path: "/work" } })),
  };
}

let host: HTMLDivElement;
let root: Root;
let api: ReturnType<typeof freshApi>;

async function render(node: ReactNode) {
  await act(async () => {
    root.render(<TooltipProvider>{node}</TooltipProvider>);
  });
  await act(async () => {});
  await act(async () => {});
}

async function clickButton(label: string) {
  const item = [...document.querySelectorAll<HTMLButtonElement>("button")]
    .find((button) => button.textContent?.trim() === label);
  if (!item) throw new Error(`Missing button: ${label}`);
  await act(async () => item.click());
}

async function editSonnetHigh() {
  const row = document.querySelector<HTMLElement>('[data-testid="profile-job-row"]');
  const edit = [...(row?.querySelectorAll<HTMLButtonElement>("button") ?? [])]
    .find((button) => button.textContent?.trim() === "Edit");
  if (!edit) throw new Error("Missing Edit button for Sonnet High");
  await act(async () => edit.click());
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

describe("Launch sheets read fresh Profiles (#2672)", () => {
  it("Providers tells the app after a Profile is saved", async () => {
    const onProfilesChanged = vi.fn();
    const save = Promise.withResolvers<(typeof loadouts)[number]>();
    api.updateLoadout.mockReturnValue(save.promise);
    await render(<Providers api={api as unknown as EngineApi} onProfilesChanged={onProfilesChanged} />);

    await editSonnetHigh();
    await clickButton("Save Profile");
    await vi.waitFor(() => expect(api.updateLoadout).toHaveBeenCalledTimes(1));
    expect(onProfilesChanged).not.toHaveBeenCalled(); // the save has not answered yet

    await act(async () => save.resolve(loadouts[0]));
    await vi.waitFor(() => expect(onProfilesChanged).toHaveBeenCalledTimes(1));
  });

  it("opening a team's launch sheet calls onLaunchOpen", async () => {
    const onLaunchOpen = vi.fn();
    await render(
      <AgentLibrary
        api={api as unknown as EngineApi}
        open
        onOpenChange={() => {}}
        workspace="/work"
        profile="Anthropic API"
        loadouts={loadouts}
        initialTab="teams"
        onLaunched={() => {}}
        onLaunchOpen={onLaunchOpen}
      />,
    );

    await clickButton("Configure & Launch");

    expect(onLaunchOpen).toHaveBeenCalledTimes(1);
  });

  it("App reloads Profiles when Providers changes and when a launch sheet opens", () => {
    expect(panelHost).toMatch(/<Providers api=\{api\}[^>]*onProfilesChanged=\{onProfilesChanged\}/);
    expect(app).toMatch(/<PanelHost[\s\S]*?onProfilesChanged=\{\(\) => void loadProfiles\(\)\}/);
    expect(app).toMatch(/<AgentLibrary[\s\S]*?onLaunchOpen=\{\(\) => void loadProfiles\(\)\}/);
    expect(app).toMatch(/const loadProfiles = useCallback\(async \(\) => \{[\s\S]*?api\.listLoadouts\(\)/);
  });
});
