// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({ codeFetch: vi.fn() }));
vi.mock("@/lib/code-fetch", () => ({
  codeFetch: mocks.codeFetch,
  getCodeSessionGeneration: () => null,
  OUTDATED_NOTICE: "outdated",
  unwrapCodeData: (raw: { data?: unknown }) => raw.data ?? raw,
}));
vi.mock("@/components/code/editor-store", () => ({
  useEditorStore: (selector: (state: unknown) => unknown) => selector({
    activePaneId: null, panes: [], pinFile: vi.fn(), setActiveFile: vi.fn(),
  }),
}));

import { FileTree } from "@/components/code/file-tree";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const WS = "/home/user";
const response = (ok: boolean, data: unknown) => ({ ok, json: async () => data });
const rootPage = { data: { path: WS, parent: "/home", entries: [
  { name: "src", path: `${WS}/src`, type: "dir" },
  { name: "README.md", path: `${WS}/README.md`, type: "file" },
], next: null } };
const fullTree = { data: { tree: [
  { name: "src", path: `${WS}/src`, type: "dir", children: [
    { name: "deep.ts", path: `${WS}/src/deep.ts`, type: "file", ext: "ts" },
  ] },
  { name: "README.md", path: `${WS}/README.md`, type: "file", ext: "md" },
] } };

const calls = (prefix: string) => mocks.codeFetch.mock.calls.filter(([url]) => String(url).startsWith(prefix));
const flush = () => act(async () => { for (let i = 0; i < 10; i++) await Promise.resolve(); });

describe("file tree shows the top folder first (#2141) and fetches the tree once (#2101)", () => {
  let host: HTMLDivElement;
  let root: ReturnType<typeof createRoot>;
  let tree: (url: string) => Promise<unknown>;

  beforeEach(() => {
    HTMLElement.prototype.scrollIntoView = vi.fn();
    localStorage.clear();
    host = document.createElement("div");
    document.body.append(host);
    root = createRoot(host);
    mocks.codeFetch.mockReset();
    mocks.codeFetch.mockImplementation(async (url: string) => {
      if (url.startsWith("/api/fs/tree")) return tree(url);
      if (url.startsWith("/api/fs/list")) {
        const path = new URL(url, "http://localhost").searchParams.get("path");
        if (path === WS) return response(true, rootPage);
        return response(true, { data: { path, parent: WS, entries: [
          { name: "deep.ts", path: `${path}/deep.ts`, type: "file" },
        ], next: null } });
      }
      return response(true, { data: { status: {} } });
    });
  });

  afterEach(async () => {
    await act(async () => root.unmount());
    host.remove();
  });

  const mount = () => act(async () => root.render(
    <FileTree sessionId="session" workspace={WS} daemonNotice={{ notice: null, busy: false, onRestart: () => {} }} />,
  ));

  it("renders the top folder while the full tree is still loading", async () => {
    tree = () => new Promise(() => {});
    await mount();
    await flush();
    expect(host.querySelector(`[data-file-row-id="${WS}/src"]`)).not.toBeNull();
    expect(host.querySelector(`[data-file-row-id="${WS}/README.md"]`)).not.toBeNull();
  });

  it("requests the full tree once per mount and swaps it in", async () => {
    tree = async () => response(true, fullTree);
    await mount();
    await flush();
    await flush();
    expect(calls("/api/fs/tree")).toHaveLength(1);
    const folder = host.querySelector(`[data-file-row-id="${WS}/src"]`) as HTMLElement;
    await act(async () => folder.click());
    await flush();
    expect(host.querySelector(`[data-file-row-id="${WS}/src/deep.ts"]`)).not.toBeNull();
    expect(calls(`/api/fs/list?path=${encodeURIComponent(`${WS}/src`)}`)).toHaveLength(0);
  });

  it("lists the top folder once when the full tree is too large", async () => {
    tree = async () => response(false, { error: { code: "tree_too_large", message: "too large" } });
    await mount();
    await flush();
    await flush();
    expect(calls("/api/fs/tree")).toHaveLength(1);
    expect(calls(`/api/fs/list?path=${encodeURIComponent(WS)}`)).toHaveLength(1);
    expect(host.querySelector(`[data-file-row-id="${WS}/src"]`)).not.toBeNull();
  });
});
