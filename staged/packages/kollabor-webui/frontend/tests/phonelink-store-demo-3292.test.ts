import { afterEach, describe, expect, it, vi } from "vitest";
import { EngineApi } from "../src/api";
import { LiveChatStore } from "../src/chat-store";
import { demoFixture } from "../src/phonelink/demo/fixture";
import { DEMO_REPLY_TEXT, DEMO_TERMINAL_TEXT, DemoTransport } from "../src/phonelink/demo/transport";

const origin = "https://store.example.test";
const stores: LiveChatStore[] = [];

function openChat(): LiveChatStore {
  const store = new LiveChatStore(new EngineApi(origin), demoFixture.session.session_id, { retryBaseMs: 0 });
  stores.push(store);
  store.start();
  return store;
}

const shown = (store: LiveChatStore) => store.rows.map((row) => [
  row.role,
  row.status,
  row.parts.map((part) => part.type === "text" ? part.text : part.type).join(" "),
]);

describe("a message typed in the phone demo (#3292)", () => {
  afterEach(() => {
    stores.splice(0).forEach((store) => store.dispose());
    vi.unstubAllGlobals();
  });

  it("is answered in the open chat, and is still there when the chat opens again", async () => {
    const demo = new DemoTransport(origin);
    vi.stubGlobal("fetch", (input: RequestInfo | URL, init?: RequestInit) => demo.fetch(input, init));
    const sample = demoFixture.chatEvent.data.rows.length;
    const store = openChat();
    await vi.waitFor(() => expect(store.rows).toHaveLength(sample));

    await store.send({ id: "typed-1", text: "Plan a settings page" });
    await store.send({ id: "typed-2", text: "And test it" });

    const exchange = [
      ["user", "completed", "Plan a settings page"],
      ["assistant", "completed", DEMO_REPLY_TEXT],
      ["user", "completed", "And test it"],
      ["assistant", "completed", DEMO_REPLY_TEXT],
    ];
    await vi.waitFor(() => expect(shown(store).slice(sample)).toEqual(exchange));
    expect(store.running).toBe(false);

    const reopened = openChat();
    await vi.waitFor(() => expect(shown(reopened).slice(sample)).toEqual(exchange));
    expect(demo.unhandledFetches).toEqual([]);
  });

  it("answers a retried message once", async () => {
    const demo = new DemoTransport(origin);
    vi.stubGlobal("fetch", (input: RequestInfo | URL, init?: RequestInit) => demo.fetch(input, init));
    const store = openChat();
    const sample = demoFixture.chatEvent.data.rows.length;
    await vi.waitFor(() => expect(store.rows).toHaveLength(sample));

    await store.send({ id: "typed-1", text: "Hello" });
    await store.send({ id: "typed-1", text: "Hello" });

    await vi.waitFor(() => expect(store.rows).toHaveLength(sample + 2));
  });

  it("says once that the terminal is a sample", async () => {
    const socket = new DemoTransport(origin).createWebSocket(
      `wss://store.example.test/sessions/${demoFixture.session.session_id}/code/terminal`,
    );
    const output: Array<{ seq: number; data: string }> = [];
    socket.addEventListener("message", (event) => {
      const message = JSON.parse(String((event as MessageEvent).data)) as { type: string; seq: number; data: string };
      if (message.type === "output") output.push(message);
    });
    await new Promise<void>((resolve) => socket.addEventListener("open", () => resolve(), { once: true }));
    socket.send(JSON.stringify({ type: "open" }));
    await vi.waitFor(() => expect(output).toHaveLength(1));

    socket.send(JSON.stringify({ type: "input", data: "l" }));
    socket.send(JSON.stringify({ type: "input", data: "s" }));

    expect(output.map((message) => message.seq)).toEqual([0, 1]);
    expect(output[1].data).toContain(DEMO_TERMINAL_TEXT);
  });
});
