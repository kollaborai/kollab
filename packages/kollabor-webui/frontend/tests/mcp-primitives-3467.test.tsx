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
  element = document.createElement("div"); document.body.append(element); root = createRoot(element);
});
afterEach(async () => { await act(async () => root.unmount()); element.remove(); });

it("loads and reads a resource only when selected and renders its content as text", async () => {
  const access = vi.fn()
    .mockResolvedValueOnce({ items: [{ name: "Report", uri: "file:///report" }] })
    .mockResolvedValueOnce({ contents: [{ text: "<img src=x onerror=alert(1)>" }] });
  const api = { accessMcpPrimitive: access } as unknown as EngineApi;
  await act(async () => root.render(<McpPrimitiveBrowser api={api} sessionId="session-a" server="docs" capabilities={["resources"]} />));
  expect(access).not.toHaveBeenCalled();
  await act(async () => [...element.querySelectorAll("button")].find((button) => button.textContent === "List Resources")?.click());
  expect(access).toHaveBeenCalledWith("session-a", "docs", "list_resources", {});
  await act(async () => [...element.querySelectorAll("button")].find((button) => button.textContent === "Read")?.click());
  expect(access).toHaveBeenCalledWith("session-a", "docs", "read_resource", { uri: "file:///report" });
  expect(element.querySelector("pre")?.textContent).toContain("<img src=x onerror=alert(1)>");
  expect(element.querySelector("img")).toBeNull();
});

it("lists prompts and retrieves a selected prompt without sending it to a chat", async () => {
  const access = vi.fn()
    .mockResolvedValueOnce({ items: [{ name: "explain" }] })
    .mockResolvedValueOnce({ messages: [{ role: "user", content: { type: "text", text: "Explain this" } }] });
  const api = { accessMcpPrimitive: access } as unknown as EngineApi;
  await act(async () => root.render(<McpPrimitiveBrowser api={api} sessionId="session-a" server="docs" capabilities={["prompts"]} />));
  await act(async () => [...element.querySelectorAll("button")].find((button) => button.textContent === "List Prompts")?.click());
  await act(async () => [...element.querySelectorAll("button")].find((button) => button.textContent === "Select")?.click());
  await act(async () => element.querySelector("form")?.requestSubmit());
  expect(access).toHaveBeenLastCalledWith("session-a", "docs", "get_prompt", { name: "explain", arguments: {} });
  expect(element.querySelector("pre")?.textContent).toContain("Explain this");
});

it("lets a user reveal entries beyond the first 200", async () => {
  const access = vi.fn().mockResolvedValue({ items: Array.from({ length: 201 }, (_, index) => ({ name: `item-${index}`, uri: `file:///${index}` })) });
  const api = { accessMcpPrimitive: access } as unknown as EngineApi;
  await act(async () => root.render(<McpPrimitiveBrowser api={api} sessionId="session-a" server="docs" capabilities={["resources"]} />));
  await act(async () => [...element.querySelectorAll("button")].find((button) => button.textContent === "List Resources")?.click());
  expect(element.textContent).toContain("Showing 200 of 201 entries");
  expect(element.textContent).not.toContain("item-200");
  await act(async () => [...element.querySelectorAll("button")].find((button) => button.textContent === "Show More")?.click());
  expect(element.textContent).toContain("item-200");
});
