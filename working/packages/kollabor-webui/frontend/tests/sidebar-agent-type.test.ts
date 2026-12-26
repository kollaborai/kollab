import { describe, expect, it } from "vitest";
import { bundleName } from "@/components/panels/panel-model";
import { resolveSidebarAgentType, sidebarTypeName } from "@/components/shell/sidebar-agent-type";

const bundledTypes = [
  "coder",
  "community",
  "creative-writer",
  "data-analyst",
  "default",
  "kollabor",
  "koordinator",
  "maintainer",
  "native",
  "pr-shepherd",
  "release-planner",
  "research",
  "system",
  "tech-dude",
  "technical-writer",
  "triager",
] as const;

describe("sidebar type names", () => {
  it.each(bundledTypes)("shows the readable %s title in the hover card", (type) => {
    expect(sidebarTypeName(type)).toBe(bundleName(type));
  });

  it("uses the session bundle before type metadata from its roster entry", () => {
    expect(resolveSidebarAgentType({ agent_type: "research", agent: "coder" }, "default")).toBe("default");
    expect(resolveSidebarAgentType({ agent_type: "", agent: "coder" }, "research")).toBe("research");
  });

  it("uses each session bundle when one identity runs different bundles across workspaces", () => {
    const poolByName = new Map([
      ["shared-agent", { name: "shared-agent", agent_type: "research", agent: "research" }],
    ]);
    const sessions = [
      { identity: "shared-agent", workspace: "/projects/research", agent: "research" },
      { identity: "shared-agent", workspace: "/projects/coding", agent: "coder" },
    ];

    const roles = sessions.map((session) => ({
      workspace: session.workspace,
      type: resolveSidebarAgentType(poolByName.get(session.identity), session.agent),
    }));

    expect(roles).toEqual([
      { workspace: "/projects/research", type: "research" },
      { workspace: "/projects/coding", type: "coder" },
    ]);
  });

  it("uses the session bundle when a present roster entry has blank type fields", () => {
    expect(resolveSidebarAgentType({ agent_type: "", agent: "" }, " research ")).toBe("research");
  });

  it("uses default only for a present roster entry with an empty type and bundle", () => {
    expect(resolveSidebarAgentType({ agent_type: "", agent: "" })).toBe("default");
    expect(resolveSidebarAgentType(undefined, "coder")).toBe("coder");
    expect(resolveSidebarAgentType(undefined, "  ")).toBeUndefined();
    expect(resolveSidebarAgentType(undefined)).toBeUndefined();
  });

  it("shows a custom title or the type ID in words and omits unknown roles", () => {
    expect(sidebarTypeName("cost-review", "  Cost Analyst  ")).toBe("Cost Analyst");
    expect(sidebarTypeName("custom-agent-v2", "  ")).toBe("Custom Agent V2");
    expect(sidebarTypeName("   ")).toBeUndefined();
    expect(sidebarTypeName(undefined, "Unrelated Name")).toBeUndefined();
  });
});
