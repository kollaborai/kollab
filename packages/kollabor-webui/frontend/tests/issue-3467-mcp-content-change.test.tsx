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

it("marks previously loaded content stale when the server changes", async () => {
  const api = { accessMcpPrimitive: vi.fn().mockResolvedValue({ items: [{ name: "Report", uri: "file:///report" }] }) } as unknown as EngineApi;
  const render = (contentRevision: string) => <McpPrimitiveBrowser api={api} sessionId="agent-a" server="docs" capabilities={["resources"]} contentRevision={contentRevision} />;
  await act(async () => root.render(render("epoch:1")));
  const list = Array.from(element.querySelectorAll("button")).find((item) => item.textContent === "List Resources");
  await act(async () => { list?.click(); });
  expect(element.textContent).toContain("Report");
  await act(async () => root.render(render("epoch:2")));
  expect(element.textContent).toContain("Server content changed. Refresh before using it.");
});
