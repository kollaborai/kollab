// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EngineApi, Persona, Team } from "@/api";
import { AgentLibrary } from "@/components/agents/AgentLibrary";

vi.mock("@/components/ui/dialog", async () => {
  const React = await import("react");
  return {
    Dialog: ({ children }: { children: React.ReactNode }) => React.createElement("div", null, children),
    DialogContent: ({ children }: { children: React.ReactNode }) => React.createElement("div", null, children),
    DialogDescription: ({ children }: { children: React.ReactNode }) => React.createElement("p", null, children),
    DialogHeader: ({ children }: { children: React.ReactNode }) => React.createElement("header", null, children),
    DialogTitle: ({ children }: { children: React.ReactNode }) => React.createElement("h2", null, children),
  };
});

vi.mock("@/components/agents/Avatar", () => ({
  Avatar: () => null,
}));

const alice = {
  name: "alice",
  display_name: "Alice",
  avatar: { kind: "gem" },
  color: [36, 117, 190],
  caste: "lead",
  role: "Lead",
  agent: "coder",
  profile: "default",
  prompt: "",
  skills: [],
  personality: "",
} as unknown as Persona;
const team: Team = {
  name: "preview-team",
  description: "",
  roster: "test",
  lead: "alice",
  source: "project",
  path: "/work/.kollab/teams/preview-team.json",
  members: [{ persona: alice, role: "Lead", agent: "coder", profile: "default", prompt: "", reports_to: null }],
};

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
  vi.restoreAllMocks();
});

describe("team lead role (#2597)", () => {
  it("shows the lead role once on the team roster row", async () => {
    const api = {
      listRosters: vi.fn().mockResolvedValue({ workspace: "/work", default: "", rosters: [], problems: [] }),
      listTeams: vi.fn().mockResolvedValue({ teams: [team], problems: [] }),
    };
    await act(async () => {
      root.render(
        <AgentLibrary
          api={api as unknown as EngineApi}
          open
          onOpenChange={() => {}}
          workspace="/work"
          profile="default"
          loadouts={[]}
          initialTab="teams"
          onLaunched={() => {}}
        />,
      );
    });
    const row = [...host.querySelectorAll("li")].find((item) => item.textContent?.includes("Alice"));
    expect(row).toBeDefined();
    const rowButton = row!.querySelector("button");
    expect(rowButton?.textContent).toContain("Alice · Lead");
    expect(rowButton?.textContent?.match(/Lead/g)).toHaveLength(1);
  });
});
