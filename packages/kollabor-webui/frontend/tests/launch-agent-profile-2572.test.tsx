import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test, vi } from "vitest";
import { EngineApi } from "../src/api.ts";

const library = readFileSync(new URL("../src/components/agents/AgentLibrary.tsx", import.meta.url), "utf8");
const sheet = readFileSync(new URL("../src/components/agents/LaunchAgentSheet.tsx", import.meta.url), "utf8");
const option = readFileSync(new URL("../src/components/agents/LoadoutOption.tsx", import.meta.url), "utf8");

test("each roster agent opens the single-agent launch sheet", () => {
  assert.match(library, /LaunchAgentSheet/);
  assert.match(library, /Launch\s*$/m);
  assert.match(sheet, /Launch \{persona\.display_name\}/);
  assert.match(sheet, /persona\.role\s*\|\|\s*"Agent"/);
  assert.match(sheet, /bundleName\(persona\.agent\)/);
});

test("the sheet lists Default before Profile details and explains the default", () => {
  assert.match(sheet, /Pick any Profile\. Default starts it on the Profile marked Default in Settings › Providers\./);
  assert.match(sheet, /loadouts\.map\(/);
  assert.match(option, /loadout\.provider_profile/);
  assert.match(option, /loadout\.model/);
  assert.match(option, /loadout\.effort/);
  assert.match(sheet, /value="default"/);
});

test("Launch Agent sends its selected Profile and folder to session creation", () => {
  assert.match(sheet, /api\.createSession\(/);
  assert.match(sheet, /profile:\s*selectedProfile === "default"\s*\?\s*undefined\s*:\s*selectedProfile/);
  assert.match(sheet, /use_default_profile:\s*selectedProfile === "default"/);
  assert.match(sheet, /workspace:\s*target/);
  assert.match(sheet, /Launch Agent/);
});

test("session creation transmits the chosen Profile and folder", async () => {
  const fetch = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) =>
    new Response(JSON.stringify(String(input).includes("/sessions") ? { session_id: "launched" } : {}), { status: 200, headers: { "Content-Type": "application/json" } }),
  );
  try {
    await new EngineApi("http://engine.test").createSession({ agent: "coder", profile: "Opus Max", workspace: "/work/target" });
    const sessionCalls = () => fetch.mock.calls.filter(([url]) => String(url).endsWith("/sessions"));
    assert.deepEqual(JSON.parse(String(sessionCalls()[0]?.[1]?.body)), {
      agent: "coder", profile: "Opus Max", workspace: "/work/target",
    });
    fetch.mockClear();
    await new EngineApi("http://engine.test").createSession({ agent: "coder", workspace: "/work/target" });
    assert.deepEqual(JSON.parse(String(sessionCalls()[0]?.[1]?.body)), {
      agent: "coder", workspace: "/work/target",
    });
  } finally {
    fetch.mockRestore();
  }
});

test("the Launch Agent footer sits on the same band as the team sheet footer", () => {
  const team = readFileSync(new URL("../src/components/agents/TeamLaunchSheet.tsx", import.meta.url), "utf8");
  assert.match(team, /bg-foreground\/\[0\.04\]/);
  assert.match(sheet, /<DialogFooter className="[^"]*bg-foreground\/\[0\.04\]/);
});
