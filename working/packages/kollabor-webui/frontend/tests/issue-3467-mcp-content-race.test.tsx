// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { McpPrimitiveBrowser } from "@/components/panels/McpPrimitiveBrowser";

let element: HTMLDivElement;
let root: ReturnType<typeof createRoot>;

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  element = document.createElement("div");
  document.body.append(element);
  root = createRoot(element);
});

afterEach(async () => {
  await act(async () => root.unmount());
  element.remove();
});

it("ignores a content response from before a server change", async () => {
  let resolveOld: (value: { items: { name: string; uri: string }[] }) => void = () => {};
  const pending = new Promise<{ items: { name: string; uri: string }[] }>((resolve) => { resolveOld = resolve; });
  const access = vi.fn().mockReturnValueOnce(pending).mockResolvedValue({ items: [{ name: "New", uri: "file:///new" }] });
  const api = { accessMcpPrimitive: access } as unknown as EngineApi;
  const render = (contentRevision: string) => <McpPrimitiveBrowser api={api} sessionId="agent-a" server="docs" capabilities={["resources"]} contentRevision={contentRevision} />;
  await act(async () => root.render(render("epoch:1")));
  const list = Array.from(element.querySelectorAll("button")).find((item) => item.textContent === "List Resources");
  await act(async () => { list?.click(); });
  await act(async () => root.render(render("epoch:2")));
  await act(async () => { resolveOld({ items: [{ name: "Old", uri: "file:///old" }] }); await pending; });
  expect(element.textContent).not.toContain("Old");
  expect(element.textContent).toContain("Server content changed. Refresh before using it.");
  await act(async () => { list?.click(); });
  expect(element.textContent).toContain("New");
  expect(element.textContent).not.toContain("Server content changed. Refresh before using it.");
});
