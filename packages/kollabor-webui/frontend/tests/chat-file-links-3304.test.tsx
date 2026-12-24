// @vitest-environment jsdom
// #3304: a file an agent names in chat opens in the Code Editor when it exists.
import { act, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

const codeFetch = vi.fn();
vi.mock("@/lib/code-fetch", () => ({
  codeFetch: (...args: unknown[]) => codeFetch(...args),
  unwrapCodeData: (raw: { data: unknown }) => raw.data,
}));

import { fileMention, FileLinksContext, useFileLinks } from "@/components/code/file-links";
import { useEditorStore } from "@/components/code/editor-store";
import { PluginTaggedMarkdown } from "@/plugins/renderers";

const FILES: Record<string, string> = {
  "docs/plan.md": "/ws/docs/plan.md",
  "src/app.ts": "/ws/src/app.ts",
  "app.ts": "/ws/src/app.ts",
};
let files = FILES;
let host: HTMLDivElement;
let root: Root;
const onShow = vi.fn();

function Chat({ children, running = false, workspace = "/ws" }: { children: ReactNode; running?: boolean; workspace?: string }) {
  const links = useFileLinks({ sessionId: "s1", workspace, running, onShow });
  return <FileLinksContext.Provider value={links}>{children}</FileLinksContext.Provider>;
}

const asked = () => codeFetch.mock.calls.map((call) => JSON.parse((call[1] as { body: string }).body).names as string[]);
const links = () => [...host.querySelectorAll<HTMLElement>('[data-slot="file-link"]')];

async function show(node: ReactNode) {
  await act(async () => root.render(node));
  await act(async () => { await vi.runAllTimersAsync(); });
}

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  vi.useFakeTimers();
  files = FILES;
  onShow.mockReset();
  codeFetch.mockReset();
  codeFetch.mockImplementation(async (_url: string, init: { body: string }) => {
    const names = JSON.parse(init.body).names as string[];
    const found = Object.fromEntries(names.filter((name) => files[name]).map((name) => [name, files[name]]));
    return { ok: true, json: async () => ({ data: { root: "/ws", files: found } }) };
  });
  useEditorStore.setState({ pendingOpen: null });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.useRealTimers();
});

test.each([
  ["docs/plan.md", { path: "docs/plan.md" }],
  ["src/app.ts:42", { path: "src/app.ts", line: 42 }],
  ["src/app.ts:42:7", { path: "src/app.ts", line: 42 }],
  ["src/app.ts:42-50", { path: "src/app.ts", line: 42 }],
  ["src/app.ts#L42-L50", { path: "src/app.ts", line: 42 }],
  ["./src/app.ts", { path: "src/app.ts" }],
  ["Makefile", { path: "Makefile" }],
  ["C:\\work\\a.md", { path: "C:\\work\\a.md" }],
  ["useState", null],
  ["https://example.com/a.md", null],
  ["mailto:a@example.com", null],
  ["localhost:3000", null],
  ["#section", null],
  ["line one.md\nline two.md", null],
  ["docs/plan.md\n", null],
  ["", null],
])("reads %j as a file mention", (text, expected) => {
  expect(fileMention(text)).toEqual(expected);
});

test("names that exist become links, the rest stay as they were, and one request checks them all", async () => {
  await show(<Chat><PluginTaggedMarkdown text={"See `docs/plan.md`, `gone.md` and `npm test`.\n\nThen `src/app.ts:42`."} /></Chat>);

  expect(links().map((link) => link.textContent)).toEqual(["docs/plan.md", "src/app.ts:42"]);
  expect(host.textContent).toContain("gone.md");
  expect(codeFetch).toHaveBeenCalledTimes(1);
  expect(codeFetch.mock.calls[0]![0]).toBe("/api/fs/resolve");
  expect(codeFetch.mock.calls[0]![2]).toEqual({ sessionId: "s1", root: "" });
  expect(asked()[0]!.sort()).toEqual(["docs/plan.md", "gone.md", "src/app.ts"]);
});

test("a click asks for the file at its line and shows the editor", async () => {
  await show(<Chat><PluginTaggedMarkdown text={"`src/app.ts:42`"} /></Chat>);

  await act(async () => links()[0]!.click());

  expect(useEditorStore.getState().pendingOpen).toEqual({ sessionId: "s1", root: "/ws", path: "/ws/src/app.ts", line: 42 });
  expect(onShow).toHaveBeenCalledTimes(1);
});

test("Enter opens a focused link", async () => {
  await show(<Chat><PluginTaggedMarkdown text={"`docs/plan.md`"} /></Chat>);

  expect(links()[0]!.tabIndex).toBe(0);
  await act(async () => { links()[0]!.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true })); });

  expect(useEditorStore.getState().pendingOpen?.path).toBe("/ws/docs/plan.md");
});

test("a Markdown link to a file opens the editor once, and a web link still opens a tab", async () => {
  await show(<Chat><PluginTaggedMarkdown text={"[`app.ts`](src/app.ts#L7) and [`docs/plan.md`](https://example.com/plan.md)"} /></Chat>);

  expect(links()).toHaveLength(1);
  await act(async () => links()[0]!.click());
  expect(onShow).toHaveBeenCalledTimes(1);
  expect(useEditorStore.getState().pendingOpen).toMatchObject({ path: "/ws/src/app.ts", line: 7 });
  const web = host.querySelector<HTMLAnchorElement>('a[href="https://example.com/plan.md"]');
  expect(web?.target).toBe("_blank");
  expect(web?.querySelector('[data-slot="file-link"]')).toBeNull();
});

test("a bare name with a line works as a Markdown link", async () => {
  await show(<Chat><PluginTaggedMarkdown text={"[app.ts:42](app.ts:42)"} /></Chat>);

  await act(async () => links()[0]!.click());
  expect(useEditorStore.getState().pendingOpen).toMatchObject({ path: "/ws/src/app.ts", line: 42 });
});

test("code blocks are left alone", async () => {
  await show(<Chat><PluginTaggedMarkdown text={"```\ndocs/plan.md\n```"} /></Chat>);

  expect(links()).toHaveLength(0);
  expect(codeFetch).not.toHaveBeenCalled();
});

test("a file made during the turn is linked when the turn ends, without asking again for known files", async () => {
  files = { "docs/plan.md": "/ws/docs/plan.md" };
  const message = <PluginTaggedMarkdown text={"`docs/plan.md` and `src/app.ts`"} />;
  await show(<Chat running>{message}</Chat>);
  expect(links().map((link) => link.textContent)).toEqual(["docs/plan.md"]);

  files = FILES;
  await show(<Chat>{message}</Chat>);

  expect(links().map((link) => link.textContent)).toEqual(["docs/plan.md", "src/app.ts"]);
  expect(asked()[1]).toEqual(["src/app.ts"]);
});

test("a chat without a folder, or outside a chat, asks nothing", async () => {
  await show(<Chat workspace=""><PluginTaggedMarkdown text={"`docs/plan.md`"} /></Chat>);
  await show(<PluginTaggedMarkdown text={"`docs/plan.md`"} />);

  expect(links()).toHaveLength(0);
  expect(codeFetch).not.toHaveBeenCalled();
});

test("a refused check leaves the names plain", async () => {
  codeFetch.mockResolvedValue({ ok: false, json: async () => ({}) });
  await show(<Chat><PluginTaggedMarkdown text={"`docs/plan.md`"} /></Chat>);

  expect(links()).toHaveLength(0);
  expect(host.textContent).toContain("docs/plan.md");
});

test("more names than one request takes go out in turn", async () => {
  const text = Array.from({ length: 250 }, (_, i) => `\`f${i}.md\``).join(" ");
  await show(<Chat><PluginTaggedMarkdown text={text} /></Chat>);

  expect(asked().map((names) => names.length)).toEqual([200, 50]);
});
