import { expect, it, vi } from "vitest";

type Stored = { sessionId: string; rows: unknown[]; updatedAt: number };

it("keeps the just-saved session when updatedAt timestamps tie", async () => {
  vi.resetModules();
  const records = new Map<string, Stored>();
  const request = <T>(result: T) => {
    const item = { result, onsuccess: null as ((event: Event) => void) | null, onerror: null as ((event: Event) => void) | null };
    queueMicrotask(() => item.onsuccess?.(new Event("success")));
    return item;
  };
  const store = {
    put: (record: Stored) => {
      records.set(record.sessionId, record);
      return request(undefined);
    },
    count: () => request(records.size),
    index: () => ({
      openKeyCursor: () => {
        const ordered = [...records.values()].sort((left, right) =>
          left.updatedAt - right.updatedAt || left.sessionId.localeCompare(right.sessionId)
        );
        let index = 0;
        const cursorRequest = {
          result: null as unknown,
          onsuccess: null as ((event: Event) => void) | null,
          onerror: null as ((event: Event) => void) | null,
        };
        const advance = () => queueMicrotask(() => {
          const record = ordered[index];
          cursorRequest.result = record ? {
            primaryKey: record.sessionId,
            delete: () => {
              records.delete(record.sessionId);
              return request(undefined);
            },
            continue: () => {
              index += 1;
              advance();
            },
          } : null;
          cursorRequest.onsuccess?.(new Event("success"));
        });
        advance();
        return cursorRequest;
      },
    }),
  };
  const database = {
    onclose: null,
    onversionchange: null,
    transaction: () => {
      const transaction = {
        oncomplete: null as ((event: Event) => void) | null,
        onabort: null,
        onerror: null,
        objectStore: () => store,
      };
      setTimeout(() => transaction.oncomplete?.(new Event("complete")), 0);
      return transaction;
    },
  };
  vi.stubGlobal("indexedDB", {
    open: () => {
      const openRequest = {
        result: database,
        onsuccess: null as ((event: Event) => void) | null,
        onerror: null as ((event: Event) => void) | null,
      };
      queueMicrotask(() => openRequest.onsuccess?.(new Event("success")));
      return openRequest;
    },
  });
  vi.spyOn(Date, "now").mockReturnValue(100);
  try {
    const { browserChatRowCache } = await import("../src/chat-row-cache");
    for (let index = 0; index < 12; index += 1) {
      await browserChatRowCache.save(`s${index}`, [{ id: `r${index}` } as never]);
    }
    await browserChatRowCache.save("a-new", [{ id: "new" } as never]);

    expect(records.has("a-new")).toBe(true);
    expect(records.size).toBe(12);
  } finally {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  }
});
