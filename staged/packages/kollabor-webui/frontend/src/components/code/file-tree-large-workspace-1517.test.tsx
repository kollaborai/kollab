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

import { FileTree } from "./file-tree";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

function response(ok: boolean, data: unknown) {
  return { ok, json: async () => data };
}

describe("large workspace file tree (#1517)", () => {
  let host: HTMLDivElement;
  let root: ReturnType<typeof createRoot>;

  beforeEach(() => {
    HTMLElement.prototype.scrollIntoView = vi.fn();
    host = document.createElement("div");
    document.body.append(host);
    root = createRoot(host);
    mocks.codeFetch.mockReset();
    mocks.codeFetch.mockImplementation(async (url: string) => {
      if (url.startsWith("/api/fs/tree")) {
        return response(false, { error: { code: "tree_too_large", message: "too large" } });
      }
      if (url.startsWith("/api/fs/list")) {
        const path = new URL(url, "http://localhost").searchParams.get("path");
        if (path === "/home/user") {
          return response(true, { data: { path, parent: path, entries: [
            { name: "project", path: "/home/user/project", type: "dir" },
          ], next: null } });
        }
        if (path === "/home/user/project" && new URL(url, "http://localhost").searchParams.has("after")) {
          return response(true, { data: { path, parent: "/home/user", entries: [
            { name: "second.ts", path: `${path}/second.ts`, type: "file" },
          ], next: null } });
        }
        if (path === "/home/user/project") {
          return response(true, { data: { path, parent: "/home/user", entries: [
            { name: "main.ts", path: `${path}/main.ts`, type: "file" },
          ], next: "cursor-1" } });
        }
        return response(true, { data: { path, parent: "/home/user", entries: [
          { name: "main.ts", path: `${path}/main.ts`, type: "file" },
        ], next: null } });
      }
      return response(true, { data: { status: {} } });
    });
  });

  afterEach(async () => {
    await act(async () => root.unmount());
    host.remove();
  });

  it("renders the usual expandable tree for a workspace whose full tree is too large", async () => {
    await act(async () => root.render(
      <FileTree sessionId="session" workspace="/home/user" daemonNotice={{ notice: null, busy: false, onRestart: () => {} }} />,
    ));
    await act(async () => Promise.resolve());

    expect(host.textContent).not.toContain("Large folder: browse one folder at a time");
    const folder = host.querySelector('[data-file-row-id="/home/user/project"]');
    expect(folder).not.toBeNull();
    await act(async () => (folder as HTMLElement).click());
    expect(host.querySelector('[data-file-row-id="/home/user/project/main.ts"]')).not.toBeNull();
    expect(host.querySelector('[data-file-row-id="/home/user/project"] svg')).not.toBeNull();
    const loadMore = Array.from(host.querySelectorAll("button")).find((button) => button.textContent === "Load more");
    expect(loadMore).toBeDefined();
    await act(async () => (loadMore as HTMLButtonElement).click());
    expect(host.querySelector('[data-file-row-id="/home/user/project/second.ts"]')).not.toBeNull();
    expect(mocks.codeFetch).toHaveBeenCalledWith("/api/fs/list?path=%2Fhome%2Fuser%2Fproject&after=cursor-1");
  });

  it("persists expanded folders when the full workspace tree is too large", async () => {
    localStorage.clear();
    await act(async () => root.render(
      <FileTree sessionId="session" workspace="/home/user" daemonNotice={{ notice: null, busy: false, onRestart: () => {} }} />,
    ));
    const folder = host.querySelector('[data-file-row-id="/home/user/project"]') as HTMLElement;
    await act(async () => folder.click());

    expect(localStorage.getItem("editor-expanded-folders-/home/user")).toBe('["/home/user/project"]');
  });

  it("reloads the contents of folders that were expanded before the workspace reload", async () => {
    localStorage.setItem("editor-expanded-folders-/home/user", '["/home/user/project"]');
    await act(async () => root.render(
      <FileTree sessionId="session" workspace="/home/user" daemonNotice={{ notice: null, busy: false, onRestart: () => {} }} />,
    ));
    await act(async () => Promise.resolve());

    expect(host.querySelector('[data-file-row-id="/home/user/project/main.ts"]')).not.toBeNull();
    expect(mocks.codeFetch).toHaveBeenCalledWith("/api/fs/list?path=%2Fhome%2Fuser%2Fproject");
  });

  it("restores an expanded folder that appears on a later root page", async () => {
    localStorage.setItem("editor-expanded-folders-/home/user", '["/home/user/project"]');
    mocks.codeFetch.mockImplementation(async (url: string) => {
      if (url.startsWith("/api/fs/tree")) {
        return response(false, { error: { code: "tree_too_large", message: "too large" } });
      }
      const params = new URL(url, "http://localhost").searchParams;
      const path = params.get("path");
      if (path === "/home/user" && params.get("after") === "root-cursor") {
        return response(true, { data: { path, parent: path, entries: [
          { name: "project", path: "/home/user/project", type: "dir" },
        ], next: "root-cursor-2" } });
      }
      if (path === "/home/user" && params.has("after")) {
        return response(true, { data: { path, parent: path, entries: [], next: null } });
      }
      if (path === "/home/user") {
        return response(true, { data: { path, parent: path, entries: [
          { name: "first", path: "/home/user/first", type: "dir" },
        ], next: "root-cursor" } });
      }
      if (path === "/home/user/project") {
        return response(true, { data: { path, parent: "/home/user", entries: [
          { name: "main.ts", path: `${path}/main.ts`, type: "file" },
        ], next: null } });
      }
      return response(true, { data: { status: {} } });
    });

    await act(async () => root.render(
      <FileTree sessionId="session" workspace="/home/user" daemonNotice={{ notice: null, busy: false, onRestart: () => {} }} />,
    ));
    await act(async () => Promise.resolve());
    const rootLoadMore = Array.from(host.querySelectorAll("button")).find((button) => button.textContent === "Load more");
    expect(rootLoadMore).toBeDefined();
    await act(async () => (rootLoadMore as HTMLButtonElement).click());

    expect(host.querySelector('[data-file-row-id="/home/user/project/main.ts"]')).not.toBeNull();
  });
});
