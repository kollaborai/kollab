// @vitest-environment jsdom
// #3304: the Code Editor opens the file the chat asked for, also when the view was never shown before.
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

const files: Record<string, string> = {};
const codeFetch = vi.fn(async (url: string) => {
  const reply = (data: unknown, ok = true) => ({ ok, status: ok ? 200 : 404, json: async () => ({ success: ok, data }) });
  if (url === "/code/folders") {
    return reply({ default: "/ws", folders: [{ path: "/ws", branch: "main" }, { path: "/other", branch: "topic" }] });
  }
  if (url.startsWith("/api/fs/file")) {
    const path = new URL(url, "http://x").searchParams.get("path")!;
    return path in files ? reply({ content: files[path] }) : reply(undefined, false);
  }
  return reply({ entries: [], tree: [], status: {} });
});
vi.mock("@/lib/code-fetch", async (original) => ({
  ...(await original<typeof import("@/lib/code-fetch")>()),
  codeFetch: (url: string) => codeFetch(url),
}));

import { CodeEditorView } from "@/components/code/CodeEditorView";
import { useEditorStore } from "@/components/code/editor-store";

let host: HTMLDivElement;
let root: Root;
const daemonNotice = { notice: null, busy: false, failure: "", waiting: false, tooOld: false, onRestart: () => {} };
const view = <CodeEditorView sessionId="s1" workspace="/ws" daemonNotice={daemonNotice as never} />;
const openPaths = () => useEditorStore.getState().panes.flatMap((pane) => pane.openPaths);
const folder = () => host.querySelector<HTMLInputElement>("#code-folder")?.value;
const ask = (path: string, line?: number, sessionId = "s1") =>
  useEditorStore.getState().setPendingOpen({ sessionId, root: "/ws", path, line });

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  window.matchMedia = ((query: string) => ({
    matches: false, media: query, addEventListener: () => {}, removeEventListener: () => {},
  })) as never;
  window.localStorage.clear();
  for (const path of Object.keys(files)) delete files[path];
  Object.assign(files, { "/ws/docs/plan.md": "# The plan", "/ws/docs/next.md": "# Next" });
  useEditorStore.setState({
    fileCache: new Map(), pendingOpen: null, pendingReveal: null,
    panes: [{ id: "p", openPaths: [], activePath: null }], activePaneId: "p", splitTree: { type: "leaf", paneId: "p" },
  });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});

test("a file asked for before the editor was ever shown opens at its line, and the next one joins it", async () => {
  ask("/ws/docs/plan.md", 7);
  await act(async () => root.render(view));

  await vi.waitFor(() => expect(host.textContent).toContain("The plan"));
  expect(useEditorStore.getState().pendingOpen).toBeNull();
  expect(useEditorStore.getState().pendingReveal).toMatchObject({ path: "/ws/docs/plan.md", line: 7, column: 1 });

  await act(async () => ask("/ws/docs/next.md"));
  await vi.waitFor(() => expect(openPaths()).toEqual(["/ws/docs/plan.md", "/ws/docs/next.md"]));
  expect(useEditorStore.getState().panes[0]!.activePath).toBe("/ws/docs/next.md");
});

test("a file that is gone says so, and the note goes away with the next file", async () => {
  await act(async () => root.render(view));
  await act(async () => ask("/ws/docs/gone.md"));

  await vi.waitFor(() => expect(host.querySelector('[role="alert"]')?.textContent).toContain("gone.md could not be opened"));
  expect(openPaths()).toEqual([]);

  await act(async () => ask("/ws/docs/plan.md"));
  await vi.waitFor(() => expect(openPaths()).toEqual(["/ws/docs/plan.md"]));
  expect(host.querySelector('[role="alert"]')).toBeNull();
});

test("another chat's file is left for that chat", async () => {
  ask("/ws/docs/plan.md", undefined, "s2");
  await act(async () => root.render(view));
  await vi.waitFor(() => expect(host.querySelector("[data-code-view]")).not.toBeNull());

  expect(openPaths()).toEqual([]);
  expect(useEditorStore.getState().pendingOpen?.sessionId).toBe("s2");
});
