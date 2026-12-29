// #2304: Session settings of an agent on another computer list that computer's profiles.
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test } from "vitest";
import { EngineApi } from "../src/api";

test("listProfiles asks a session's own daemon with session=", async () => {
  const api = new EngineApi("http://engine");
  const paths: string[] = [];
  (api as unknown as { json: (p: string) => Promise<unknown> }).json = async (p: string) => (
    paths.push(p), { profiles: [] }
  );
  await api.listProfiles("", "remote 1");
  await api.listProfiles("/f");
  await api.listProfiles();
  expect(paths).toEqual(["/profiles?session=remote%201", "/profiles?workspace=%2Ff", "/profiles"]);
});

test("App gives Agent Settings of a remote agent that agent's own profiles", () => {
  const src = readFileSync(path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../src/App.tsx"), "utf8");
  expect(src).toMatch(/api\.listProfiles\("", remoteSettingsId\)/);
  const profileSelection = src.match(/const settingsProfiles = ([\s\S]*?);/);
  expect(profileSelection).not.toBeNull();
  expect(profileSelection?.[1]).toContain('settingsMode === "agent" && settingsSession?.device');
  expect(profileSelection?.[1]).toContain("remoteProfiles.session === settingsSession.session_id ? remoteProfiles.profiles : []");
  expect(profileSelection?.[1]).toMatch(/:\s*profiles$/);
  expect(src).toMatch(/<PanelHost\s+key=\{host\.key\}[\s\S]*?profiles=\{settingsProfiles\}/);
});
