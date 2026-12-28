import { describe, expect, it, vi } from "vitest";
import { LiveChatStore, type ChatTransport } from "../src/chat-store";
import type { ChatRow, ChatStreamEvent } from "../src/chat-stream";
import type { ChatRowCache } from "../src/chat-row-cache";

const row: ChatRow = {
  id: "r1",
  seq: 1,
  kind: "reply",
  role: "assistant",
  turn_id: "t1",
  status: "completed",
  parts: [{ type: "text", text: "done" }],
  created_at: "2026-11-25T00:00:00Z",
};
const event = (seq: number, type: string, data: unknown): ChatStreamEvent => ({
  seq,
  conversation_uid: "conv-1",
  generation: "daemon-1",
  type,
  data,
} as ChatStreamEvent);
const snapshot = event(1, "snapshot", {
  rows: [row], next_seq: 2, older: null, turns: [], inputs: [],
});

function transport(events: ChatStreamEvent[]): ChatTransport {
  return {
    request: vi.fn(async () => new Response("{}", { status: 202 })),
    streamChatEvents: vi.fn(async (_id, _cursor, signal, onEvent, onOpen) => {
      onOpen?.();
      events.forEach((item) => onEvent?.(item));
      await new Promise<void>((resolve) => signal?.addEventListener("abort", () => resolve()));
    }),
  };
}

function indexedDbHarness(oldVersion: number, initial: Record<string, unknown>[] = []) {
  const records = new Map(initial.map((record) => [String(record.sessionId), record]));
  const request = <T>(result: T) => {
    const item: { result: T; onsuccess: ((event: Event) => void) | null; onerror: ((event: Event) => void) | null } = {
      result,
      onsuccess: null,
      onerror: null,
    };
    queueMicrotask(() => item.onsuccess?.(new Event("success")));
    return item;
  };
  let cursorRequest: ReturnType<typeof request<IDBCursorWithValue | null>> | undefined;
  const cursorDelete = vi.fn(() => records.delete("s0"));
  const cursorContinue = vi.fn(() => queueMicrotask(() => {
    if (cursorRequest) {
      cursorRequest.result = null;
      cursorRequest.onsuccess?.(new Event("success"));
    }
  }));
  const store = {
    createIndex: vi.fn(),
    put: vi.fn((record: Record<string, unknown>) => {
      records.set(String(record.sessionId), record);
      return request(undefined);
    }),
    delete: vi.fn((key: IDBValidKey) => records.delete(String(key))),
    get: vi.fn((key: IDBValidKey) => request(records.get(String(key)))),
    count: vi.fn(() => request(records.size)),
    getAll: vi.fn(() => request([...records.values()])),
    index: vi.fn(() => ({
      openKeyCursor: vi.fn(() => {
        const cursor = {
          primaryKey: "s0",
          delete: cursorDelete,
          continue: cursorContinue,
        } as unknown as IDBCursor;
        cursorRequest = request(cursor as IDBCursorWithValue);
        return cursorRequest;
      }),
    })),
  } as unknown as IDBObjectStore;
  const databases: IDBDatabase[] = [];
  const open = vi.fn((_name: string, _version: number) => {
    const transaction = {
      objectStore: vi.fn(() => store),
      oncomplete: null as ((event: Event) => void) | null,
      onabort: null as ((event: Event) => void) | null,
      onerror: null as ((event: Event) => void) | null,
    } as unknown as IDBTransaction;
    const database = {
      onclose: null as ((event: Event) => void) | null,
      onversionchange: null as ((event: Event) => void) | null,
      transaction: vi.fn(() => {
        queueMicrotask(() => transaction.oncomplete?.(new Event("complete")));
        return transaction;
      }),
      createObjectStore: vi.fn(() => store),
      close: vi.fn(),
    } as unknown as IDBDatabase;
    databases.push(database);
    const result: {
      result: IDBDatabase;
      transaction: IDBTransaction;
      onupgradeneeded: ((event: IDBVersionChangeEvent) => void) | null;
      onsuccess: ((event: Event) => void) | null;
      onerror: ((event: Event) => void) | null;
    } = {
      result: database,
      transaction,
      onupgradeneeded: null,
      onsuccess: null,
      onerror: null,
    };
    queueMicrotask(() => {
      if (_version > oldVersion) result.onupgradeneeded?.({ oldVersion } as IDBVersionChangeEvent);
      result.onsuccess?.(new Event("success"));
    });
    return result;
  });
  return { databases, open, records, store, cursorDelete };
}

describe("issue 2103 chat row cache", () => {
  it("does not save rows again for input.state or turn.state events", async () => {
    const cache: ChatRowCache = { load: vi.fn(async () => null), save: vi.fn(async () => {}) };
    const store = new LiveChatStore(transport([
      snapshot,
      event(2, "input.state", { id: "web-a1", state: "started", turn_id: "t1" }),
      event(3, "turn.state", { turn_id: "t1", state: "running", input_ids: ["web-a1"] }),
    ]), "s1", { cache });
    store.start();
    await vi.waitFor(() => expect(store.running).toBe(true));
    expect(cache.save).not.toHaveBeenCalled();
    store.dispose();
    expect(cache.save).toHaveBeenCalledTimes(1);
  });

  it("upgrades v1 rows with an updatedAt index and keeps the saved rows", async () => {
    vi.resetModules();
    const saved = { sessionId: "s1", rows: [row], updatedAt: 1 };
    const harness = indexedDbHarness(1, [saved]);
    vi.stubGlobal("indexedDB", { open: harness.open });
    const { browserChatRowCache } = await import("../src/chat-row-cache");

    await expect(browserChatRowCache.load("s1")).resolves.toEqual([row]);
    expect(harness.open).toHaveBeenCalledWith("kollab-chat-rows-v1", 2);
    expect(harness.store.createIndex).toHaveBeenCalledWith("updatedAt", "updatedAt");
    vi.unstubAllGlobals();
  });

  it("evicts by the updatedAt cursor without reading every session", async () => {
    vi.resetModules();
    const initial = Array.from({ length: 12 }, (_, index) => ({
      sessionId: `s${index}`,
      rows: [row],
      updatedAt: index,
    }));
    const harness = indexedDbHarness(2, initial);
    vi.stubGlobal("indexedDB", { open: harness.open });
    const { browserChatRowCache } = await import("../src/chat-row-cache");

    await browserChatRowCache.save("s12", [row]);
    expect(harness.store.getAll).not.toHaveBeenCalled();
    expect(harness.cursorDelete).toHaveBeenCalledOnce();
    expect(harness.records.size).toBe(12);
    vi.unstubAllGlobals();
  });

  it("reopens after IndexedDB closes its cached handle", async () => {
    vi.resetModules();
    const harness = indexedDbHarness(2);
    vi.stubGlobal("indexedDB", { open: harness.open });
    const { browserChatRowCache } = await import("../src/chat-row-cache");

    await browserChatRowCache.load("s1");
    harness.databases[0].onclose?.(new Event("close"));
    await browserChatRowCache.load("s1");
    expect(harness.open).toHaveBeenCalledTimes(2);
    vi.unstubAllGlobals();
  });
});
