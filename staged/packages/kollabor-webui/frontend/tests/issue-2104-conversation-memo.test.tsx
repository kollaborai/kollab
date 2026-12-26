// @vitest-environment jsdom
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import { describe, expect, it, vi } from "vitest";
import { toRepository, toThreadMessageLike } from "../src/chat-runtime";
import { applyChatStreamEvent, initialStreamState, ChatStoreProvider, useChatStore, type ChatSnapshot, type ChatStoreView, type LiveStore } from "../src/chat-store";
import type { ChatRow } from "../src/chat-stream";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
const row = (id: string, parts: ChatRow["parts"], turn_id: string | null = null): ChatRow => ({
  id, seq: 1, kind: "tool", role: "assistant", turn_id, status: "complete", parts, created_at: "2026-01-01T00:00:00Z",
});
const event = (seq: number, type: string, data: unknown) => ({ seq, type, data, conversation_uid: "c", generation: "g" });

describe("streaming conversion", () => {
  it("converts settled tool arguments once across 100 appends, including grouped tools", () => {
    const args = Array.from({ length: 50 }, (_, i) => ({ payload: `large-🌍-${i}` }));
    const tools = args.map((arg, i) => row(`tool-${i}`, [{ type: "tool-call", tool_call_id: `${i}`, tool_name: "write_file", args: arg, result: "ok" }], "t"));
    const reply = { ...row("reply", [{ type: "text", text: "" }]), kind: "reply" as const };
    let state = applyChatStreamEvent(initialStreamState, event(1, "snapshot", { rows: [...tools, reply], next_seq: 2, older: null, turns: [], inputs: [] })).state;
    const stringify = vi.spyOn(JSON, "stringify");
    try {
      toRepository(state.rows);
      for (let i = 0; i < 100; i++) {
        const result = applyChatStreamEvent(state, event(i + 2, "row.append", { id: "reply", part: 0, text: "é" }));
        expect(result.outcome.kind).toBe("applied");
        state = result.state;
        toRepository(state.rows);
      }
      expect(stringify.mock.calls.filter(([value]) => args.includes(value as typeof args[number]))).toHaveLength(50);
      expect(state.rows.at(-1)?.parts[0]).toEqual({ type: "text", text: "é".repeat(100) });
    } finally { stringify.mockRestore(); }
  });

  it("updates status when a turn changes and converts replacement parts", () => {
    const original = { ...row("reply", [{ type: "text", text: "" }], "t"), kind: "reply" as const, status: "running" };
    expect(toThreadMessageLike(original, { t: { turn_id: "t", state: "running", input_ids: [] } }).status).toEqual({ type: "running" });
    expect(toThreadMessageLike(original, { t: { turn_id: "t", state: "complete", input_ids: [] } }).status).toBeUndefined();
    expect(toThreadMessageLike({ ...original, parts: [{ type: "text", text: "new" }] }).content).toEqual([{ type: "text", text: "new" }]);
  });

  it("keeps actions stable across snapshots and switches them with the store", () => {
    const snapshot: ChatSnapshot = { rows: [], inputs: {}, turns: {}, goalReplies: {}, running: false, connection: "live", hasEarlier: false, olderStatus: "idle" };
    function fake() {
      let current = snapshot;
      const listeners = new Set<() => void>();
      const store = { getSnapshot: () => current, subscribe: (fn: () => void) => { listeners.add(fn); return () => listeners.delete(fn); }, send: vi.fn(), sendNow: vi.fn(), cancel: vi.fn(), stop: vi.fn(), loadOlder: vi.fn(), retry: vi.fn(), checkGoalReply: vi.fn() };
      return { store: store as unknown as LiveStore, send: store.send, update: () => { current = { ...current, rows: [...current.rows] }; listeners.forEach((fn) => fn()); } };
    }
    const first = fake(), second = fake();
    const seen: ChatStoreView[] = [];
    function Probe() { seen.push(useChatStore()); return null; }
    const root = createRoot(document.createElement("div"));
    try {
      act(() => root.render(createElement(ChatStoreProvider, { store: first.store }, createElement(Probe))));
      act(() => { for (let i = 0; i < 100; i++) first.update(); });
      for (const name of ["send", "sendNow", "cancel", "stop", "loadOlder", "retry", "checkGoalReply"] as const) expect(seen.at(-1)![name]).toBe(seen[0][name]);
      act(() => root.render(createElement(ChatStoreProvider, { store: second.store }, createElement(Probe))));
      expect(seen.at(-1)!.send).not.toBe(seen[0].send);
      seen.at(-1)!.send({ id: "x", text: "hi" });
      expect(second.send).toHaveBeenCalledOnce();
      expect(first.send).not.toHaveBeenCalled();
    } finally { act(() => root.unmount()); }
  });
});
