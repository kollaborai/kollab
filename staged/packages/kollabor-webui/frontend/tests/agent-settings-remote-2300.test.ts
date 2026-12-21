// #2300: Agent Settings of an agent on another computer offers Appearance, and no Hub card it cannot read.
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test } from "vitest";
import type { LiveAgent } from "../src/api";
import { agentSettingsAreas } from "../src/components/shell/live-agent";

const running = { agent_id: "a1", name: "koordinator" } as LiveAgent;

test("an agent on another computer gets Appearance and no Hub card", () => {
  expect(agentSettingsAreas({ identity: "koordinator", device: "far" }, undefined)).toEqual({
    appearance: true,
    hub: false,
  });
});

test("an agent on this computer: Appearance while it runs, the Hub card always", () => {
  expect(agentSettingsAreas({ identity: "koordinator", device: "" }, running)).toEqual({ appearance: true, hub: true });
  expect(agentSettingsAreas({ identity: "koordinator", device: "" }, undefined)).toEqual({
    appearance: false,
    hub: true,
  });
  expect(agentSettingsAreas({ identity: "", device: "" }, undefined)).toEqual({ appearance: false, hub: false });
});

test("App builds Agent Settings from agentSettingsAreas", () => {
  const src = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../src/App.tsx");
  expect(readFileSync(src, "utf8")).toMatch(/agentSettingsAreas\(settingsSession, settingsAgent\)/);
});
