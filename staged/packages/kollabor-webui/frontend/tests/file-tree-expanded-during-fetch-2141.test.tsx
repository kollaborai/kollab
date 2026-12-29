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
function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => { resolve = done; });
  return { promise, resolve };
}
const response = (data: unknown) => ({ ok: true, json: async () => data });

describe("file tree expansion during the initial full-tree fetch (#2141)", () => {
  let host: HTMLDivElement;
  let root: ReturnType<typeof createRoot>;
  let full: ReturnType<typeof deferred<unknown>>;
  let child: ReturnType<typeof deferred<unknown>>;

  beforeEach(() => {
    host = document.createElement("div");
    document.body.append(host);
    root = createRoot(host);
    full = deferred();
    child = deferred();
    localStorage.clear();
    HTMLElement.prototype.scrollIntoView = vi.fn();
    mocks.codeFetch.mockReset();
    mocks.codeFetch.mockImplementation((url: string) => {
      if (url.startsWith("/api/fs/tree")) return full.promise;
      if (url.includes("path=%2Fhome%2Fuser%2Fsrc")) return child.promise;
      return Promise.resolve(response({ data: {
        path: WS,
        entries: [{ name: "src", path: `${WS}/src`, type: "dir" }],
        next: null,
      } }));
    });
  });

  afterEach(async () => {
    await act(async () => root.unmount());
    host.remove();
  });

  it("preserves full-tree children when the earlier folder page resolves late", async () => {
    await act(async () => root.render(
      <FileTree sessionId="s" workspace={WS} daemonNotice={{ notice: null, busy: false, onRestart: () => {} }} />,
    ));
    await act(async () => { await Promise.resolve(); });
    const folder = host.querySelector(`[data-file-row-id="${WS}/src"]`) as HTMLElement;
    await act(async () => { folder.click(); await Promise.resolve(); });

    const fullTree = { data: { tree: [{ name: "src", path: `${WS}/src`, type: "dir", children: [
      { name: "a.ts", path: `${WS}/src/a.ts`, type: "file" },
      { name: "b.ts", path: `${WS}/src/b.ts`, type: "file" },
    ] }] } };
    await act(async () => { full.resolve(response(fullTree)); await Promise.resolve(); });
    const firstPage = { data: { path: `${WS}/src`, entries: [
      { name: "a.ts", path: `${WS}/src/a.ts`, type: "file" },
    ], next: "cursor" } };
    await act(async () => { child.resolve(response(firstPage)); await Promise.resolve(); });

    expect(host.querySelector(`[data-file-row-id="${WS}/src/b.ts"]`)).not.toBeNull();
  });
});
