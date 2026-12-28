import { describe, expect, it, vi } from "vitest";
import { EngineApi } from "../src/api";

describe("settings for a connected device", () => {
  it("routes agent reads and writes through the selected session", async () => {
    const api = new EngineApi();
    const request = vi.spyOn(api, "request").mockImplementation(async () => Response.json({}));
    const remote = api.remoteAgentSettings("agent@other");
    await remote.getAgentDefinition("agent", "/other-home");
    await remote.updateAgentDefinition("agent", { scope: "project", workspace: "/other-home", tools: [] });
    expect(request.mock.calls.map(([path, init]) => [path, JSON.parse(String(init?.body))])).toEqual([
      ["/sessions/agent%40other/agent-settings/definition", {}],
      ["/sessions/agent%40other/agent-settings/save_definition", {
        body: { scope: "project", workspace: "/other-home", tools: [] },
      }],
    ]);
  });

  it("routes device settings and panel actions without falling back to the local engine", async () => {
    const api = new EngineApi();
    const request = vi.spyOn(api, "request").mockImplementation(async () => Response.json({}));
    const device = api.remoteDeviceSettings("agent@other");
    await device.listProfiles();
    await device.getPanel("agent@other", "voice");
    await device.panelAction("agent@other", "config", "save", { target: "local", changes: {} });
    expect(request.mock.calls.map(([path, init]) => [path, JSON.parse(String(init?.body))])).toEqual([
      ["/sessions/agent%40other/agent-settings/resource", { method: "GET", resource: "/profiles" }],
      ["/sessions/agent%40other/agent-settings/read_panel", { panel: "voice" }],
      ["/sessions/agent%40other/agent-settings/save_panel", { panel: "config", action: "save", body: { target: "local", changes: {} } }],
    ]);
  });
});
