// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterAll, afterEach, beforeEach, expect, test, vi } from "vitest";

const codeFetch = vi.fn();
vi.mock("@/lib/code-fetch", () => ({
  codeFetch: (...args: unknown[]) => codeFetch(...args),
  unwrapCodeData: (raw: { data: unknown }) => raw.data,
}));

import { EditorPane } from "@/components/code/editor-pane";
import { useEditorStore } from "@/components/code/editor-store";

let host: HTMLDivElement;
let root: Root;
const scrollIntoView = vi.fn();
const originalScrollIntoView = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "scrollIntoView");

afterAll(() => {
  if (originalScrollIntoView) Object.defineProperty(HTMLElement.prototype, "scrollIntoView", originalScrollIntoView);
  else Reflect.deleteProperty(HTMLElement.prototype, "scrollIntoView");
});

beforeEach(() => {
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { configurable: true, value: scrollIntoView });
  scrollIntoView.mockClear();
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  codeFetch.mockReset();
  codeFetch.mockResolvedValue({ ok: true, json: async () => ({ data: { content: "# Target file" } }) });
  useEditorStore.setState({
    fileCache: new Map(),
    panes: [{ id: "pane-2562", openPaths: [], activePath: null }],
    activePaneId: "pane-2562",
    splitTree: { type: "leaf", paneId: "pane-2562" },
  });
  useEditorStore.getState().openFile(
    "pane-2562",
    "/work/docs/guide.md",
    "guide.md",
    ".md",
    "[Next guide](next.md)",
  );
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.restoreAllMocks();
});

test("clicking a relative Markdown link opens its target in the Code Editor", async () => {
  await act(async () => {
    root.render(<EditorPane paneId="pane-2562" rootPath="/work" showFilePicker={false} onOpenFiles={() => {}} />);
  });

  const link = host.querySelector<HTMLAnchorElement>('a[href="next.md"]');
  expect(link).not.toBeNull();
  await act(async () => link!.click());

  expect(useEditorStore.getState().panes[0]?.activePath).toBe("/work/docs/next.md");
  expect(codeFetch).toHaveBeenCalledWith(
    "/api/fs/file?workspace=%2Fwork&path=%2Fwork%2Fdocs%2Fnext.md",
  );
  expect(host.textContent).toContain("Target file");
});

test("a preview link opens in its own pane when another pane is active", async () => {
  useEditorStore.setState((state) => ({
    panes: [...state.panes, { id: "other-pane", openPaths: [], activePath: null }],
    activePaneId: "other-pane",
    splitTree: {
      type: "split", direction: "horizontal", sizePercent: 50,
      first: { type: "leaf", paneId: "pane-2562" },
      second: { type: "leaf", paneId: "other-pane" },
    },
  }));
  await act(async () => {
    root.render(<EditorPane paneId="pane-2562" rootPath="/work" showFilePicker={false} onOpenFiles={() => {}} />);
  });

  const link = host.querySelector<HTMLAnchorElement>('a[href="next.md"]');
  expect(link).not.toBeNull();
  await act(async () => link!.click());

  expect(useEditorStore.getState().panes[0]?.activePath).toBe("/work/docs/next.md");
  expect(useEditorStore.getState().panes[1]?.openPaths).toEqual([]);
});

test("a link to the current Markdown file does not navigate away", async () => {
  useEditorStore.getState().updateContent("/work/docs/guide.md", "[Section](guide.md#section)");
  await act(async () => {
    root.render(<EditorPane paneId="pane-2562" rootPath="/work" showFilePicker={false} onOpenFiles={() => {}} />);
  });

  const link = host.querySelector<HTMLAnchorElement>('a[href="guide.md#section"]');
  expect(link).not.toBeNull();
  let prevented = false;
  document.addEventListener("click", (event) => {
    prevented = event.defaultPrevented;
    event.preventDefault();
  }, { once: true });
  await act(async () => link!.click());
  expect(prevented).toBe(true);
  expect(useEditorStore.getState().panes[0]?.activePath).toBe("/work/docs/guide.md");
});

test("relative links resolve from directories containing URL delimiters", async () => {
  useEditorStore.getState().openFile(
    "pane-2562", "/work/a#b?c/guide.md", "guide.md", ".md", "[Next guide](next.md)",
  );
  await act(async () => {
    root.render(<EditorPane paneId="pane-2562" rootPath="/work" showFilePicker={false} onOpenFiles={() => {}} />);
  });

  const link = host.querySelector<HTMLAnchorElement>('a[href="next.md"]');
  expect(link).not.toBeNull();
  await act(async () => link!.click());
  expect(useEditorStore.getState().panes[0]?.activePath).toBe("/work/a#b?c/next.md");
});

test("section links scroll to headings in the current or newly opened preview", async () => {
  useEditorStore.getState().updateContent(
    "/work/docs/guide.md", "# Section\n\n[Here](guide.md#section) [Fragment](#section) [Next](next.md#target-file)",
  );
  await act(async () => {
    root.render(<EditorPane paneId="pane-2562" rootPath="/work" showFilePicker={false} onOpenFiles={() => {}} />);
  });

  for (const href of ["guide.md#section", "#section"]) {
    const link = host.querySelector<HTMLAnchorElement>(`a[href="${href}"]`);
    expect(link).not.toBeNull();
    await act(async () => link!.click());
    expect(host.querySelector("h1")?.id).toBe("section");
    expect(scrollIntoView).toHaveBeenCalled();
    scrollIntoView.mockClear();
  }

  const next = host.querySelector<HTMLAnchorElement>('a[href="next.md#target-file"]');
  await act(async () => next!.click());
  expect(host.querySelector("h1")?.id).toBe("target-file");
  expect(scrollIntoView).toHaveBeenCalled();
});
