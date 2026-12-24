import { describe, expect, it, vi } from "vitest";
import { isChatStreamEvent } from "../src/chat-stream";
import { projectTrajectory } from "../src/components/trajectory/trajectory-records";
import { demoFixture } from "../src/phonelink/demo/fixture";
import { DEMO_BANNER_TEXT, DemoTransport } from "../src/phonelink/demo/transport";

const responseJson = async (response: Response) => response.json() as Promise<Record<string, unknown>>;

describe("PhoneLink store demo (#2148)", () => {
  it("keeps the fixture renderable by each phone screen", () => {
    expect(demoFixture.agentPool.agents).toHaveLength(2);
    expect(demoFixture.sessions.sessions).toHaveLength(1);
    expect(isChatStreamEvent(demoFixture.chatEvent)).toBe(true);

    const chatRows = demoFixture.chatEvent.data.rows;
    const toolCalls = chatRows.flatMap((row) => row.parts).filter((part) => part.type === "tool-call");
    expect(toolCalls).toHaveLength(3);

    const records = projectTrajectory(demoFixture.historyPage.history);
    expect(records.some((record) => record.kind === "tool")).toBe(true);
    expect(records.filter((record) => record.kind === "tool")).toHaveLength(3);

    expect(demoFixture.terminal.transcript).toContain("pytest");
    expect(demoFixture.files.tree.length).toBeGreaterThan(0);
    expect(demoFixture.files.content).toContain("reload");
  });

  it("serves boot, chat, records, files, and terminal data only from the fixture", async () => {
    const transport = new DemoTransport("https://store.example.test");

    expect(await responseJson(await transport.fetch("/api/config"))).toMatchObject(demoFixture.config);
    expect(await responseJson(await transport.fetch("/sessions"))).toMatchObject(demoFixture.sessions);
    expect(await responseJson(await transport.fetch("/agents?scope=computer"))).toMatchObject(demoFixture.agentPool);
    expect(await responseJson(await transport.fetch("/agent-types"))).toEqual({ types: [], count: 0 });
    expect(await responseJson(await transport.fetch("/profiles/choices"))).toMatchObject(demoFixture.boot.profileChoices);
    expect(await responseJson(await transport.fetch("/agents/appearance"))).toMatchObject(demoFixture.boot.agentAppearance);
    expect(await responseJson(await transport.fetch("/rosters?workspace=%2Fdemo%2Fworkspace"))).toMatchObject(demoFixture.boot.rosters);
    expect(await responseJson(await transport.fetch("/sessions/demo-session/mcp"))).toMatchObject(demoFixture.boot.sessionMcp);
    expect(await responseJson(await transport.fetch("/mcp/servers"))).toMatchObject(demoFixture.boot.mcpServers);
    expect(await responseJson(await transport.fetch("/media?session_id=demo-session"))).toMatchObject(demoFixture.boot.media);
    expect(await responseJson(await transport.fetch("/sessions/demo-session/state"))).toMatchObject(demoFixture.boot.sessionState);
    expect(await responseJson(await transport.fetch("/sessions/demo-session/context"))).toMatchObject(demoFixture.boot.sessionContext);
    expect(await responseJson(await transport.fetch("/sessions/demo-session/history?limit=50&tool_output=full")))
      .toMatchObject(demoFixture.historyPage);
    expect(await responseJson(await transport.fetch("/sessions/demo-session/code/fs/tree?workspace=%2Fdemo%2Fworkspace")))
      .toMatchObject({ success: true, data: { tree: demoFixture.files.tree } });
    expect(await responseJson(await transport.fetch("/sessions/demo-session/code/fs/file?path=%2Fdemo%2Fworkspace%2Fsrc%2Freload.py")))
      .toMatchObject({ success: true, data: { content: demoFixture.files.content } });
    expect(await responseJson(await transport.fetch("/sessions/demo-session/code/terminal/env")))
      .toMatchObject({ success: true, data: demoFixture.terminal.env });
    expect(DEMO_BANNER_TEXT).toBe("Demo — pair your computer to run real agents.");
    expect(transport.unhandledFetches).toEqual([]);

    transport.createWebSocket("wss://store.example.test/sessions/demo-session/code/terminal").close();
    expect(transport.socketUrls.map((url) => new URL(url).host)).toEqual(["store.example.test"]);
    expect(transport.unhandledSockets).toEqual([]);
  });

  it("keeps writes local and gives the pairing action instead of throwing", async () => {
    const pairAction = vi.fn();
    const transport = new DemoTransport("https://store.example.test", pairAction);

    const response = await transport.fetch("/sessions/demo-session/inputs", {
      method: "POST",
      body: JSON.stringify({ text: "run this" }),
    });

    expect(response.status).toBe(403);
    expect(pairAction).toHaveBeenCalledOnce();

    const socket = transport.createWebSocket("wss://store.example.test/sessions/demo-session/code/terminal");
    expect(() => socket.send(JSON.stringify({ type: "input", data: "too early" }))).not.toThrow();
    await new Promise<void>((resolve) => socket.addEventListener("open", () => resolve(), { once: true }));
    expect(() => socket.send(new Uint8Array([1]))).not.toThrow();
    expect(() => socket.send(JSON.stringify({ type: "input", data: "echo unsafe" }))).not.toThrow();
    expect(pairAction).toHaveBeenCalledTimes(4);
    expect(transport.writes).toEqual([
      "POST /sessions/demo-session/inputs",
      "WebSocket input",
      "WebSocket input",
      "WebSocket input",
    ]);
    expect(transport.unhandledFetches).toEqual([]);
  });
});
