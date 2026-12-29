// @vitest-environment jsdom
// #3478: on a phone the list lies over the editor, so everything in it that opens a file closes it: also a commit in
// Git's log, and a match in the Code Editor's search.
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

vi.setConfig({ testTimeout: 120_000 }); // only a hang ends a wait here

const COMMIT = { hash: "abcd1234", shortHash: "abcd", message: "the last commit", author: "Test", date: "today", refs: "" };
const CHANGED = { path: "slow.txt", name: "slow.txt", staged: false, unstaged: true, untracked: false, statusCode: " M" };
const GIT: Record<string, unknown> = {
  status: { branch: "main", upstream: null, ahead: 0, behind: 0, files: [CHANGED] },
  list_branches: { current: "main", branches: [] },
  log: { entries: [COMMIT] },
  show_commit: { content: "the patch" },
};
const { opened, head } = vi.hoisted(() => ({ opened: [] as string[], head: Promise.withResolvers<{ content: string }>() }));
const answer = (action: string) => (action === "show" ? head.promise : GIT[action]);
vi.mock("@/lib/code-fetch", async (load) => ({
  ...(await load<typeof import("@/lib/code-fetch")>()),
  codeFetch: async (url: string, init?: RequestInit) => {
    const data = url.startsWith("/api/git")
      ? await answer((JSON.parse(String(init?.body)) as { action: string }).action)
      : url.startsWith("/api/fs/search")
        ? { results: [{ path: "found.txt", line: 3, column: 1, text: "needle here" }], truncated: false }
        : { default: "/w", folders: [{ path: "/w", branch: "main" }] };
    return new Response(JSON.stringify({ success: true, data }));
  },
}));
vi.mock("@/components/code/open-file", async (load) => ({
  ...(await load<object>()),
  openWorkspaceFile: async (_workspace: string, path: string) => (opened.push(path), true),
  openWorkspaceDiff: async (_workspace: string, path: string) => void opened.push(`diff ${path}`),
}));
vi.mock("@/components/code/split-container", () => ({ SplitContainer: () => null }));
vi.mock("@/components/code/quick-open", () => ({ QuickOpen: () => null, FileTypeIcon: () => null }));
vi.mock("@/components/code/file-tree", () => ({ FileTree: () => <div>file tree</div> }));
import { CodeEditorView } from "@/components/code/CodeEditorView";
import { useEditorStore } from "@/components/code/editor-store";

let host: HTMLElement;
let root: ReturnType<typeof createRoot>;
const listOpen = () => host.querySelector('[aria-label="Files sidebar"]')?.getAttribute("aria-pressed");
const press = (selector: string) => act(async () => host.querySelector<HTMLElement>(selector)!.click());
const show = (mode: "git" | "code") =>
  act(async () => root.render(<CodeEditorView sessionId="s1" workspace="/w" mode={mode} daemonNotice={{} as never} />));

beforeEach(() => {
  vi.stubGlobal("matchMedia", () => ({ matches: true, addEventListener() {}, removeEventListener() {} }));
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.unstubAllGlobals();
});

it("closes the list at the tap on a changed file, not when its slow answer comes", async () => {
  await show("git");
  await vi.waitFor(() => expect(host.querySelector('[title="slow.txt"]')).not.toBeNull(), 60_000);
  expect(listOpen()).toBe("true");
  await press('[title="slow.txt"]');
  expect(listOpen()).toBe("false");

  await show("code");
  await press('[aria-label="Files sidebar"]'); // the person looks at the files meanwhile
  await act(async () => head.resolve({ content: "before" }));

  await vi.waitFor(() => expect(opened).toEqual(["diff /w/slow.txt"]), 60_000);
  expect(listOpen()).toBe("true");
});

it("shows a commit from the log without the list over it", async () => {
  await show("git");
  await vi.waitFor(() => expect(host.querySelector('[title="Log"]')).not.toBeNull(), 60_000);
  await press('[title="Log"]');
  await vi.waitFor(() => expect(host.textContent).toContain("the last commit"), 60_000);
  expect(listOpen()).toBe("true");

  await press('[title="Open commit diff"]');

  expect(listOpen()).toBe("false");
  await vi.waitFor(() => expect(useEditorStore.getState().fileCache.get("\0commit:abcd1234")?.content).toBe("the patch"), 60_000);
});

it("shows a match from the search without the list over it", async () => {
  await show("code");
  await press('[aria-label="Files sidebar"]');
  await press('[aria-label="Search"]');
  const field = host.querySelector<HTMLInputElement>("input")!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(field, "needle");
    field.dispatchEvent(new Event("input", { bubbles: true }));
  });
  const match = () => [...host.querySelectorAll<HTMLElement>("div")].find((row) => row.textContent === "3needle here");
  await vi.waitFor(() => expect(match()).toBeDefined(), 60_000);
  expect(listOpen()).toBe("true");

  await act(async () => match()!.click());

  expect(opened.at(-1)).toBe("/w/found.txt");
  expect(listOpen()).toBe("false");
});
