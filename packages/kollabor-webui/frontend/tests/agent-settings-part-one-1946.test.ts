import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../src");
const read = (file: string) => readFileSync(path.join(root, file), "utf8");

describe("Agent Settings part one (#1946)", () => {
  it("opens the chosen session's settings and keeps agent appearance embedded", () => {
    const app = read("App.tsx");
    const row = read("components/shell/AgentSidebarRow.tsx");
    const gem = read("components/gems/GemStudio.tsx");
    expect(row).toContain('label: "Agent Settings"');
    expect(app).toMatch(/agentSettingsFor/);
    expect(app).toMatch(/settingsSession[\s\S]*?agentSettingsFor[\s\S]*?activeSession/);
    expect(app).toMatch(/openProperties\s*=\s*\(sessionId: string/);
    expect(gem).toMatch(/export function AgentAppearance/);
    expect(gem).toMatch(/embedded/);
  });

  it("hides Appearance when unavailable and defaults to Session", () => {
    const host = read("components/panels/PanelHost.tsx");
    expect(host).toMatch(/appearance\s*\?\s*AGENT_SETTINGS_TABS/);
    expect(host).toMatch(/agentTab\s*===\s*"appearance"\s*&&\s*!appearance\s*\?\s*"session"/);
  });

  it("rolls the Hub switch back when the engine rejects the change", () => {
    const settings = read("components/panels/SessionSettings.tsx");
    expect(settings).toMatch(/await hub\.set\(enabled\)/);
    expect(settings).toMatch(/catch[\s\S]*?setHubOn\(!enabled\)/);
    expect(settings).toMatch(/setMessage\(\{ ok: false/);
  });

  it("supports optional field groups and renders group navigation", () => {
    const api = read("api.ts");
    const host = read("components/panels/PanelHost.tsx");
    expect(api).toMatch(/group\?: string/);
    expect(host).toMatch(/field\.group/);
  });
});
