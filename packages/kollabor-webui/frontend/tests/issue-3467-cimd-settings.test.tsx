// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { McpSettings } from "@/components/panels/McpSettings";

let element: HTMLDivElement;
let root: ReturnType<typeof createRoot>;
beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  element = document.createElement("div"); document.body.append(element); root = createRoot(element);
});
afterEach(async () => { await act(async () => root.unmount()); element.remove(); });

it("shows the public metadata URL and preserves it when editing an HTTP server", async () => {
  const metadata = "https://client.example/client.json?version=public";
  const api = {
    listMcpServers: vi.fn().mockResolvedValue({ servers: { docs: {
      type: "http", url: "https://resource.example/mcp", client_metadata_url: metadata,
    } } }),
    updateMcpServer: vi.fn().mockResolvedValue({ ok: true }),
  } as unknown as EngineApi;
  await act(async () => root.render(<McpSettings api={api} />));
  await act(async () => [...element.querySelectorAll("button")].find((button) => button.textContent === "Edit")?.click());
  const input = element.querySelector<HTMLInputElement>("input[name=client-metadata-url]");
  expect(input?.value).toBe(metadata);
  expect(element.textContent).toContain("This public address is sent to the sign-in provider");
  await act(async () => element.querySelector("form")?.requestSubmit());
  expect(api.updateMcpServer).toHaveBeenCalledWith("docs", expect.objectContaining({ client_metadata_url: metadata }));
});

it("clears the metadata URL explicitly without changing the server URL", async () => {
  const api = {
    listMcpServers: vi.fn().mockResolvedValue({ servers: { docs: {
      type: "http", url: "https://resource.example/mcp", client_metadata_url: "https://client.example/client.json",
    } } }),
    updateMcpServer: vi.fn().mockResolvedValue({ ok: true }),
  } as unknown as EngineApi;
  await act(async () => root.render(<McpSettings api={api} />));
  await act(async () => [...element.querySelectorAll("button")].find((button) => button.textContent === "Edit")?.click());
  const input = element.querySelector<HTMLInputElement>("input[name=client-metadata-url]")!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, "");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => element.querySelector("form")?.requestSubmit());
  expect(api.updateMcpServer).toHaveBeenCalledWith("docs", expect.objectContaining({
    url: "https://resource.example/mcp", client_metadata_url: null,
  }));
});

it("does not show metadata settings for a local process", async () => {
  const api = { listMcpServers: vi.fn().mockResolvedValue({ servers: { local: {
    type: "stdio", command: "node server.js",
  } } }) } as unknown as EngineApi;
  await act(async () => root.render(<McpSettings api={api} />));
  await act(async () => [...element.querySelectorAll("button")].find((button) => button.textContent === "Edit")?.click());
  expect(element.querySelector("input[name=client-metadata-url]")).toBeNull();
});
