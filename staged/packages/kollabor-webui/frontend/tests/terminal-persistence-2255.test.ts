// @vitest-environment jsdom
import { act, createElement, type Dispatch, type SetStateAction } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";

import { usePersistentTerminalViewState } from "../src/components/terminal/TerminalView";
import {
  flushTerminalOutputBuffer,
  retainOutputHistory,
  terminalIdentity,
} from "../src/components/terminal/use-terminal-ws-connection";


let host: HTMLDivElement;
let root: Root;

type Tab = { id: number; generation: number };
let setTabs: Dispatch<SetStateAction<Tab[]>> | undefined;
let setActiveId: Dispatch<SetStateAction<number>> | undefined;

function PersistenceProbe({ session }: { session: string }) {
  const view = usePersistentTerminalViewState(`${session}\0device-a\0/repo`);
  setTabs = view.setTabs;
  setActiveId = view.setActiveId;
  return createElement("output", {
    "data-tabs": view.tabs.map((tab) => tab.id).join(","),
    "data-active-tab": view.activeId,
  });
}

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
  setTabs = undefined;
  setActiveId = undefined;
});

describe("terminal persistence (#2255)", () => {
  it("keeps terminal identities isolated by session and workspace", () => {
    const identities = [
      terminalIdentity("session-a", "/repo"),
      terminalIdentity("session-b", "/repo"),
      terminalIdentity("session-a", "/other"),
      terminalIdentity("session-b", "/other"),
    ];

    expect(new Set(identities).size).toBe(4);
  });

  it("restores A's tabs and active selection after A to B to A while keeping B isolated", () => {
    act(() => root.render(createElement(PersistenceProbe, { session: "agent-a" })));
    act(() => setTabs?.([{ id: 7, generation: 0 }, { id: 8, generation: 0 }]));
    act(() => setActiveId?.(8));
    expect(host.querySelector("output")?.dataset.tabs).toBe("7,8");
    expect(host.querySelector("output")?.dataset.activeTab).toBe("8");

    act(() => root.render(createElement(PersistenceProbe, { key: "agent-b", session: "agent-b" })));
    expect(host.querySelector("output")?.dataset.tabs).toBe("1");
    act(() => setTabs?.([{ id: 9, generation: 0 }]));
    act(() => setActiveId?.(9));
    expect(host.querySelector("output")?.dataset.tabs).toBe("9");
    expect(host.querySelector("output")?.dataset.activeTab).toBe("9");

    act(() => root.render(createElement(PersistenceProbe, { key: "agent-a", session: "agent-a" })));
    expect(host.querySelector("output")?.dataset.tabs).toBe("7,8");
    expect(host.querySelector("output")?.dataset.activeTab).toBe("8");
  });

  it("replays saved output when the viewer subscribes before connection setup", () => {
    const buffer = ["old output\r\n"];
    const received: string[] = [];
    const listeners = new Set([(data: string) => received.push(data)]);

    flushTerminalOutputBuffer(buffer, listeners);

    expect(received).toEqual(["old output\r\n"]);
    expect(buffer).toEqual([]);
  });

  it("keys the mounted terminal view by session to prevent cross-agent state bleed", () => {
    const appSource = readFileSync(
      "src/App.tsx",
      "utf8",
    );
    expect(appSource).toContain(
      'key={`${session.session_id}:${session.device ?? ""}:${workspace}`}',
    );
  });

  it("keeps an explicit tab identity scoped to its session and workspace", () => {
    const tab = terminalIdentity("session-a", "/repo", "device-a|tab-1");
    expect(tab).not.toBe(terminalIdentity("session-b", "/repo", "device-a|tab-1"));
    expect(tab).not.toBe(terminalIdentity("session-a", "/other", "device-a|tab-1"));
    expect(tab).toBe(terminalIdentity("session-a", "/repo", "device-a|tab-1"));
  });

  it("bounds replay history, even when one frame is larger than the cap", () => {
    const history: string[] = [];
    expect(retainOutputHistory(history, "x".repeat(25), 10)).toBe(true);
    expect(history.join("")).toBe("x".repeat(10));
    expect(retainOutputHistory(history, "tail", 10)).toBe(true);
    expect(history.join("").length).toBeLessThanOrEqual(10);
    expect(history.join("").endsWith("tail")).toBe(true);
  });

  it("keeps chunk order and drops the oldest chunks first", () => {
    const history: string[] = [];
    expect(retainOutputHistory(history, "aaaa", 10)).toBe(false);
    expect(retainOutputHistory(history, "bbbb", 10)).toBe(false);
    expect(retainOutputHistory(history, "cccc", 10)).toBe(true);
    expect(history).toEqual(["bbbb", "cccc"]);
    expect(retainOutputHistory(history, "dd", 10)).toBe(false);
    expect(history).toEqual(["bbbb", "cccc", "dd"]);
  });

  it("retains many small output frames without rescanning the full history", () => {
    const history: string[] = [];
    const state = { start: 0, size: 0 };
    const started = performance.now();
    for (let i = 0; i < 10_000; i += 1)
      retainOutputHistory(history, "x", undefined, state);
    const elapsedMs = performance.now() - started;

    expect(history.slice(state.start).join("")).toBe("x".repeat(10_000));
    expect(state.size).toBe(10_000);
    expect(elapsedMs).toBeLessThan(1_000);
  }, 20_000);
});
