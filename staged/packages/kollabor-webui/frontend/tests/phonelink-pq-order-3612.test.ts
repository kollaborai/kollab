import { expect, vi } from "vitest";

// Exercise the existing priority test with the second decryption completing first.
vi.mock("../src/phonelink/phone-mux", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../src/phonelink/phone-mux")>();
  let calls = 0;
  let releaseFirst: (() => void) | undefined;
  const secondOpened = new Promise<void>((resolve) => { releaseFirst = resolve; });
  return {
    ...actual,
    openMuxPacket: async (...args: Parameters<typeof actual.openMuxPacket>) => {
      if (!expect.getState().currentTestName?.includes("prioritizes HIGH frames")) {
        return actual.openMuxPacket(...args);
      }
      const call = calls++;
      if (call === 0) await secondOpened;
      const packet = await actual.openMuxPacket(...args);
      if (call === 1) queueMicrotask(() => queueMicrotask(() => releaseFirst?.()));
      return packet;
    },
  };
});

await import("./phonelink-pq-mux-2051.test");
