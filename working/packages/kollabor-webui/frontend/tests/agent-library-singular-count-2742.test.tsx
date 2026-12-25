// @vitest-environment jsdom
import { act, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { EngineApi } from "@/api";
import { AgentLibrary } from "@/components/agents/AgentLibrary";

vi.mock("@/components/agents/Avatar", () => ({ Avatar: () => null }));
vi.mock("@/components/ui/dialog", () => {
  const renderChildren = ({ children }: { children: ReactNode }) => children;
  return {
    Dialog: ({ children, open }: { children: ReactNode; open: boolean }) => (open ? children : null),
    DialogContent: renderChildren,
    DialogDescription: renderChildren,
    DialogHeader: renderChildren,
    DialogTitle: renderChildren,
  };
});

const onePersona = {
  name: "coder",
  display_name: "Coder",
  role: "Writes code",
  personality: "",
  skills: [],
  profile: "",
  prompt: "",
  caste: "builder",
  role_aliases: [],
  avatar: null,
  agent: "",
};

let host: HTMLDivElement;
let root: Root;

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});

describe("Agent library count labels (#2742)", () => {
  it("uses a singular label for a roster containing one persona", async () => {
    const api = {
      listRosters: vi.fn(async () => ({
        workspace: "/work",
        default: "crew",
        rosters: [{
          name: "crew",
          display_name: "Crew",
          description: "",
          avatar: null,
          source: "bundled",
          path: "",
          personas: [onePersona],
        }],
        problems: [],
      })),
      listTeams: vi.fn(async () => ({ teams: [], problems: [] })),
      listWorkspaces: vi.fn(async () => ({ home: { path: "/work" } })),
    };

    await act(async () => {
      root.render(
        <AgentLibrary
          api={api as unknown as EngineApi}
          open
          onOpenChange={() => {}}
          workspace="/work"
          profile=""
          loadouts={[]}
          onLaunched={() => {}}
        />,
      );
    });
    await act(async () => {});

    expect(document.body.textContent).toContain("Bundled · 1 Agent · Folder Default");
    expect(document.body.textContent).not.toContain("1 Agents");
  });

  it("uses a singular label for a team containing one member", async () => {
    const api = {
      listRosters: vi.fn(async () => ({
        workspace: "/work",
        default: "crew",
        rosters: [],
        problems: [],
      })),
      listTeams: vi.fn(async () => ({
        teams: [{
          name: "solo",
          description: "",
          roster: "crew",
          lead: "coder",
          source: "bundled" as const,
          path: "",
          members: [{
            persona: onePersona,
            role: "Writes code",
            agent: "",
            profile: "",
            prompt: "",
            reports_to: null,
          }],
        }],
        problems: [],
      })),
      listWorkspaces: vi.fn(async () => ({ home: { path: "/work" } })),
    };

    await act(async () => {
      root.render(
        <AgentLibrary
          api={api as unknown as EngineApi}
          open
          onOpenChange={() => {}}
          workspace="/work"
          profile=""
          loadouts={[]}
          onLaunched={() => {}}
          initialTab="teams"
        />,
      );
    });
    await act(async () => {});

    expect(document.body.textContent).toContain("Bundled · 1 Agent");
    expect(document.body.textContent).not.toContain("1 Agents");
  });
});
