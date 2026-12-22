// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { jsx } from "react/jsx-runtime";
import type { EngineApi, Session } from "../src/api";
import { roleDisplayName, roleNameFromBundles } from "../src/components/panels/panel-model";
import { AgentTypeGlyph } from "../src/components/shell/AgentTypeGlyph";
import { AgentSystemPrompt } from "../src/components/panels/AgentSystemPrompt";
import { SessionSettings } from "../src/components/panels/SessionSettings";
import { PromptsPage, PromptsView } from "../src/components/prompts/PromptsPage";
import { PromptsApi } from "../src/prompts-api";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

describe("role display names", () => {
  it("uses the role's supplied title", () => {
    expect(roleDisplayName("dispute-resolution", "Dispute Resolution Specialist"))
      .toBe("Dispute Resolution Specialist");
    expect(roleDisplayName("pr-shepherd", "PR Shepherd")).toBe("PR Shepherd");
    expect(roleDisplayName("default", "Agent")).toBe("Agent");
  });

  it("uses the existing bundle label when a title is unavailable", () => {
    expect(roleDisplayName("transaction-coordinator")).toBe("Transaction Coordinator");
    expect(roleDisplayName("tech-dude", "")).toBe("Tech Dude");
    expect(roleDisplayName(null, null)).toBe("Default");
  });

  it("looks up a role by ID without changing the ID", () => {
    const bundles = [{ name: "pr-shepherd", display_name: "PR Shepherd" }];
    expect(roleNameFromBundles("pr-shepherd", bundles)).toBe("PR Shepherd");
    expect(roleNameFromBundles("transaction-coordinator", bundles)).toBe("Transaction Coordinator");
    expect(bundles[0].name).toBe("pr-shepherd");
  });

  it("keeps titles and divisions from the prompts API", async () => {
    const api = new PromptsApi({
      request: async () => new Response(JSON.stringify({ bundles: [
        { bundle: "pr-shepherd", source: "bundled", display_name: "PR Shepherd", division: "Kollab Maintainers" },
      ] })),
    });
    const result = await api.listPrompts();
    expect(result.prompts[0]).toMatchObject({
      bundle: "pr-shepherd", display_name: "PR Shepherd", division: "Kollab Maintainers",
    });
  });

  it("renders the title throughout prompts while keeping the command ID", () => {
    const noop = () => {};
    const html = renderToStaticMarkup(jsx(PromptsView, {
      libraries: [], roles: ["pr-shepherd"], roleNames: { "pr-shepherd": "PR Shepherd" },
      loadError: null, target: { kind: "role", name: "pr-shepherd" }, groups: [],
      composition: null, variant: "all",
      selected: { id: "header", key: "header", title: "Header", tokens: 0, origin: "library",
        library: "defaults", ref: "defaults/header", checkable: true, included: true,
        usedBy: 1, edited: false, overridden: false },
      stored: { content: "old", changed: false }, draft: "new", tab: "edit", preview: null,
      busy: false, message: null, editorOpen: true,
      onOpenTarget: noop, onSelectRow: noop, onToggleRow: noop, onVariant: noop,
      onAddVariant: noop, onAddLibrary: noop, onAddSection: noop, onDraftChange: noop,
      onTab: noop, onSave: noop, onReset: noop, onEditInLibrary: noop, onCloseEditor: noop,
    }));
    expect(html.match(/PR Shepherd/g)?.length).toBeGreaterThanOrEqual(4);
    expect(html).toContain("Save for PR Shepherd");
    expect(html).toContain("--agent pr-shepherd");
  });

  it("uses the role title for the sidebar glyph's accessible label", () => {
    const html = renderToStaticMarkup(jsx(AgentTypeGlyph, { type: "pr-shepherd", displayName: "PR Shepherd" }));
    expect(html).toContain('aria-label="PR Shepherd"');
    expect(html).toContain('title="PR Shepherd"');
    expect(html).toContain("⚑");
  });

  it("loads role titles on the prompts page and opens the unchanged ID", async () => {
    const api = {
      listLibraries: async () => ({ libraries: [], roles: ["default", "pr-shepherd"] }),
      listPrompts: async () => ({ prompts: [
        { bundle: "default", display_name: "Agent" },
        { bundle: "pr-shepherd", display_name: "PR Shepherd" },
      ] }),
      listSections: async () => ({ sections: [] }),
      getComposition: async () => ({ variants: { all: { exclude: [], add: [] } } }),
    } as unknown as PromptsApi;
    const host = document.createElement("div");
    document.body.append(host);
    const root = createRoot(host);
    try {
      await act(async () => root.render(jsx(PromptsPage, { api })));
      const row = Array.from(host.querySelectorAll<HTMLButtonElement>('[data-testid="role-row"]'))
        .find((button) => button.textContent?.includes("PR Shepherd"));
      expect(row).toBeDefined();
      await act(async () => row?.click());
      expect(host.querySelector('[data-testid="target-title"]')?.textContent).toBe("PR Shepherd");
      expect(host.textContent).toContain("--agent pr-shepherd");
    } finally {
      await act(async () => root.unmount());
      host.remove();
    }
  });

  it("resolves session role titles in that session's workspace", async () => {
    const listAgentBundles = vi.fn(async (workspace: string) => ({ bundles: [{
      name: "specialist", display_name: workspace === "/one" ? "Dispute Specialist" : "Claims Specialist",
    }] }));
    const api = {
      listAgentBundles,
      getSessionState: async () => ({ system: {} }),
      loadConfig: async () => ({}),
    } as unknown as EngineApi;
    const session = { session_id: "session", agent: "specialist", workspace: "/one" } as Session;
    const host = document.createElement("div");
    document.body.append(host);
    const root = createRoot(host);
    const render = (value: Session) => jsx(SessionSettings, {
      api, session: value, profiles: [], onSessionUpdated: () => {},
    });
    try {
      await act(async () => root.render(render(session)));
      expect(host.textContent).toContain("Dispute Specialist");
      await act(async () => root.render(render({ ...session, workspace: "/two" })));
      expect(host.textContent).toContain("Claims Specialist");
      expect(listAgentBundles.mock.calls.map(([workspace]) => workspace)).toEqual(["/one", "/two"]);
    } finally {
      await act(async () => root.unmount());
      host.remove();
    }
  });

  it("labels the role prompt without changing the agent used to load it", async () => {
    const getAgentDefinition = vi.fn(async () => ({
      name: "pr-shepherd", system_prompt: "Review", description: null,
      tools: null, skills: [], layer: "project", type: null, sections: null,
    }));
    const listAgentBundles = vi.fn(async () => ({ bundles: [{ name: "pr-shepherd", display_name: "PR Shepherd" }] }));
    const api = {
      getAgentDefinition,
      listAgentBundles,
    } as unknown as EngineApi;
    const host = document.createElement("div");
    document.body.append(host);
    const root = createRoot(host);
    try {
      await act(async () => root.render(jsx(AgentSystemPrompt, {
        api, agent: "pr-shepherd", workspace: "/work", onAgentTypeTab: () => {},
      })));
      expect(host.textContent).toContain("Instructions for PR Shepherd.");
      expect(getAgentDefinition).toHaveBeenCalledWith("pr-shepherd", "/work");
      await act(async () => root.render(jsx(AgentSystemPrompt, {
        api, agent: "pr-shepherd", workspace: "/work", remote: true, onAgentTypeTab: () => {},
      })));
      expect(host.textContent).toContain("Instructions for Pr Shepherd.");
      expect(listAgentBundles).toHaveBeenCalledTimes(1);
    } finally {
      await act(async () => root.unmount());
      host.remove();
    }
  });
});
