import { expect, it, vi } from "vitest";

function deferred() {
  let resolve!: () => void;
  const promise = new Promise<void>((done) => { resolve = done; });
  return { promise, resolve };
}

it("loads a session while an unrelated cache write is still queued", async () => {
  vi.resetModules();
  const transactionModes: IDBTransactionMode[] = [];
  const writeStarted = deferred();
  const releaseWrite = deferred();
  const request = <T>(result: T): IDBRequest<T> => {
    const item = { result, onsuccess: null as ((event: Event) => void) | null, onerror: null as ((event: Event) => void) | null };
    queueMicrotask(() => item.onsuccess?.(new Event("success")));
    return item as unknown as IDBRequest<T>;
  };
  const store = {
    put: vi.fn(() => request(undefined)),
    get: vi.fn(() => request(undefined)),
    count: vi.fn(() => request(1)),
    getAll: vi.fn(() => request([])),
    delete: vi.fn(),
    index: vi.fn(() => ({ openKeyCursor: vi.fn(() => request(null)) })),
  };
  const database = {
    onclose: null,
    onversionchange: null,
    transaction: vi.fn((_: string, mode: IDBTransactionMode) => {
      transactionModes.push(mode);
      const transaction = {
        objectStore: () => store,
        oncomplete: null as ((event: Event) => void) | null,
        onabort: null as ((event: Event) => void) | null,
        onerror: null as ((event: Event) => void) | null,
      };
      if (mode === "readwrite") {
        writeStarted.resolve();
        void releaseWrite.promise.then(() => transaction.oncomplete?.(new Event("complete")));
      }
      return transaction as unknown as IDBTransaction;
    }),
  } as unknown as IDBDatabase;
  const open = vi.fn(() => {
    const result = { result: database, onsuccess: null as ((event: Event) => void) | null, onerror: null as ((event: Event) => void) | null };
    queueMicrotask(() => result.onsuccess?.(new Event("success")));
    return result as unknown as IDBOpenDBRequest;
  });
  vi.stubGlobal("indexedDB", { open });

  try {
    const { browserChatRowCache } = await import("../src/chat-row-cache");
    const pendingWrite = browserChatRowCache.save("writer", [{ id: "r" } as never]);
    await writeStarted.promise;

    const pendingLoad = browserChatRowCache.load("reader");
    await Promise.resolve();
    expect(transactionModes).toContain("readonly");
    await expect(pendingLoad).resolves.toBeNull();

    releaseWrite.resolve();
    await pendingWrite;
  } finally {
    releaseWrite.resolve();
    vi.unstubAllGlobals();
  }
});
