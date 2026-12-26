// #2161: the background poll asks for the engine's own cached agent lists. Only what a person does makes the computer
// build new ones.
import { readFileSync } from "node:fs";
import { afterEach, expect, it, vi } from "vitest";
import { EngineApi } from "../src/api";

const asked: string[] = [];
const api = () => {
  vi.stubGlobal("fetch", async (url: string) => {
    if (String(url) === "/api/config") return Response.json({ token: "t" });
    asked.push(String(url));
    return Response.json({ agents: [], live: [] });
  });
  return new EngineApi("http://engine.test");
};
afterEach(() => {
  asked.length = 0;
  vi.unstubAllGlobals();
});

it("asks for no new list in the background", async () => {
  const [pool, launch] = await api().pollAgents("/work", new AbortController().signal);

  expect(asked).toEqual(["http://engine.test/agents?scope=computer", "http://engine.test/agents?workspace=%2Fwork"]);
  expect([pool.agents, launch.agents]).toEqual([[], []]);
});

it.each([
  ["does something", (engine: EngineApi) => Promise.all([engine.listAgentPool(true), engine.listLaunchPool("/work")])],
  ["opens a list of agents", (engine: EngineApi) => engine.pollAgents("/work", undefined, true)],
])("asks for new lists when a person %s", async (_what, ask) => {
  await ask(api());

  expect(asked).toEqual([
    "http://engine.test/agents?scope=computer&refresh=true",
    "http://engine.test/agents?refresh=true&workspace=%2Fwork",
  ]);
});

it("polls with the background request, and refreshes after what a person does", () => {
  const app = readFileSync(new URL("../src/App.tsx", import.meta.url), "utf8");
  const poll = app.slice(app.indexOf("= startBackgroundPoll("), app.indexOf("// A page served from an older"));

  // The chats and the agents have a poll each: one that takes long, or never answers, does not hold up the other.
  expect(poll.match(/= startBackgroundPoll\(async \(/g)).toHaveLength(2);
  expect(poll).toContain("await api.pollAgents(workspacePathRef.current.trim(), signal, fresh)");
  expect(poll).not.toMatch(/listAgentPool|listLaunchPool/);
  const action = app.slice(app.indexOf("const refreshAgentPool = "), app.indexOf("// Another folder lists other free agents"));
  expect(action).toContain("api.listAgentPool(true)");
  expect(action).toContain("api.listLaunchPool(workspacePathRef.current.trim())");
  // A background answer that is on its way can be older than what a person got: it must not come over that.
  expect(action.indexOf("agentPoll.current?.drop()")).toBeGreaterThan(action.indexOf("await Promise.all("));
  expect(action.indexOf("agentPoll.current?.drop()")).toBeLessThan(action.indexOf("setAgents(next)"));
  const folder = app.slice(app.indexOf("// Another folder lists other free agents"), app.indexOf("}, [workspacePath, applyLaunchPool]);"));
  expect(folder).toMatch(/agentPoll\.current\?\.drop\(\);\s+applyLaunchPool\(/);
});
