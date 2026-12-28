// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { readFileSync } from "node:fs";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { EngineApi, ModelChoice, Session } from "../src/api";
import { AGENT_SETTINGS_TABS } from "../src/components/panels/AgentSettings";
import { SessionSettings } from "../src/components/panels/SessionSettings";

vi.mock("../src/hooks/use-role-bundles", () => ({ useRoleBundles: () => [] }));
vi.mock("../src/components/panels/VersionsSection", () => ({ VersionsSection: () => null }));
vi.mock("../src/components/shell/ModelPicker", () => ({
  ModelPicker: ({ onPick, disabled }: { onPick: (choice: ModelChoice) => void; disabled?: boolean }) => (
    <button disabled={disabled} onClick={() => onPick({ profile: "native", provider: "openai", model: "model-b", effort: "high" })}>Pick model</button>
  ),
}));

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
const host = document.createElement("div");
const root = createRoot(host);
afterEach(() => { act(() => root.render(null)); host.remove(); });

describe("Agent Settings session (#3049)", () => {
  it("puts Session first and opens it for live agents", () => {
    expect(AGENT_SETTINGS_TABS[0]?.id).toBe("session");
    expect(AGENT_SETTINGS_TABS.map(({ id }) => id)).toEqual([
      "session", "system-prompt", "agent-type", "appearance", "tools", "skills", "mcp-servers", "plugins",
    ]);
    const app = readFileSync("src/App.tsx", "utf8");
    const open = app.slice(app.indexOf("const openProperties ="), app.indexOf("const switchSettingsMode ="));
    expect(open).toContain('setAgentSettingsTab("session")');
  });

  it("applies a picker choice to the selected session", async () => {
    const session = { session_id: "one", profile: "native", model: "model-a" } as Session;
    const updated = { ...session, model: "model-b", effort: "high" };
    const setSessionProfile = vi.fn(async () => updated);
    const onSessionUpdated = vi.fn();
    const api = { getSessionState: async () => ({}), setSessionProfile } as unknown as EngineApi;
    document.body.append(host);
    await act(async () => root.render(<SessionSettings api={api} session={session} profiles={[{ name: "native", provider: "openai" }]} onSessionUpdated={onSessionUpdated} />));
    expect(host.textContent).not.toContain("Model Override (Optional)");
    const button = [...host.querySelectorAll("button")].find((element) => element.textContent === "Pick model");
    expect(button).toBeDefined();
    await act(async () => button!.click());
    expect(setSessionProfile).toHaveBeenCalledWith("one", "native", "model-b", "high");
    expect(onSessionUpdated).toHaveBeenCalledWith(updated);
  });
});
