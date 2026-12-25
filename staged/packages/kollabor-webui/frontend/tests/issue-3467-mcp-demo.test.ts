import { expect, it } from "vitest";
import { DemoTransport } from "../src/phonelink/demo/transport";

it("serves an empty MCP interaction list locally in the store demo", async () => {
  const demo = new DemoTransport("https://store.example.test");
  const response = await demo.fetch("/sessions/demo-session/mcp/interactions");
  expect(response.status).toBe(200);
  expect(await response.json()).toEqual({ requests: [] });
  expect(demo.unhandledFetches).toEqual([]);
  const answer = await demo.fetch("/sessions/demo-session/mcp/docs/interactions/request", { method: "POST" });
  expect(answer.status).toBe(403);
});
