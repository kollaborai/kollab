// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { McpInteraction } from "@/components/panels/McpInteraction";

it("shows the server and submits a reviewed form without putting it in chat", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const element = document.createElement("div"); document.body.append(element);
  const root = createRoot(element);
  const id = "a".repeat(32);
  const api = {
    listMcpElicitations: vi.fn().mockResolvedValueOnce({ requests: [{ id, server: "docs", mode: "form", message: "Choose a name",
      schema: { type: "object", properties: { name: { type: "string", title: "Name", default: "Ada" } }, required: ["name"] } }] })
      .mockResolvedValue({ requests: [] }),
    respondMcpElicitation: vi.fn().mockResolvedValue({ ok: true }),
  } as unknown as EngineApi;
  try {
    await act(async () => root.render(<McpInteraction api={api} sessionId="agent" />));
    expect(element.textContent).toContain("docs");
    expect(element.textContent).toContain("Choose a name");
    expect(element.textContent).toContain("Decline");
    expect(element.textContent).toContain("Cancel");
    await act(async () => element.querySelector("form")?.requestSubmit());
    expect(api.respondMcpElicitation).toHaveBeenCalledWith("agent", "docs", id, "accept", { name: "Ada" });
  } finally { await act(async () => root.unmount()); element.remove(); }
});

it("shows the entire URL and opens it only after a user click", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const element = document.createElement("div"); document.body.append(element);
  const root = createRoot(element);
  const open = vi.spyOn(window, "open").mockImplementation(() => null);
  const url = "https://identity.example/authorize?flow=fixture";
  const api = { listMcpElicitations: vi.fn().mockResolvedValue({ requests: [{ id: "b".repeat(32), server: "docs", mode: "url", message: "Continue", url }] }) } as unknown as EngineApi;
  try {
    await act(async () => root.render(<McpInteraction api={api} sessionId="agent" />));
    expect(element.textContent).toContain(url);
    expect(element.textContent).toContain("identity.example");
    expect(open).not.toHaveBeenCalled();
    await act(async () => [...element.querySelectorAll("button")].find((button) => button.textContent === "Open Link")?.click());
    expect(open).toHaveBeenCalledWith(url, "_blank", "noopener,noreferrer");
  } finally { open.mockRestore(); await act(async () => root.unmount()); element.remove(); }
});

it("refuses URLs containing empty user information", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const element = document.createElement("div"); document.body.append(element);
  const root = createRoot(element);
  const open = vi.spyOn(window, "open").mockImplementation(() => null);
  const api = { listMcpElicitations: vi.fn().mockResolvedValue({ requests: [{ id: "c".repeat(32), server: "docs", mode: "url", message: "Continue", url: "https://@identity.example/authorize" }] }) } as unknown as EngineApi;
  try {
    await act(async () => root.render(<McpInteraction api={api} sessionId="agent" />));
    expect(element.textContent).toContain("invalid or unsafe address");
    expect(element.textContent).not.toContain("Open Link");
    expect(open).not.toHaveBeenCalled();
  } finally { open.mockRestore(); await act(async () => root.unmount()); element.remove(); }
});

it("preserves valid empty values in required schema properties", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const element = document.createElement("div"); document.body.append(element);
  const root = createRoot(element);
  const id = "d".repeat(32);
  const api = {
    listMcpElicitations: vi.fn().mockResolvedValueOnce({ requests: [{ id, server: "docs", mode: "form", message: "Choose",
      schema: { type: "object", properties: {
        name: { type: "string", default: "" }, choice: { type: "string", enum: ["", "other"], default: "" },
        tags: { type: "array", items: { type: "string", enum: ["one"] }, default: [] },
      }, required: ["name", "choice", "tags"] } }] }).mockResolvedValue({ requests: [] }),
    respondMcpElicitation: vi.fn().mockResolvedValue({ ok: true }),
  } as unknown as EngineApi;
  try {
    await act(async () => root.render(<McpInteraction api={api} sessionId="agent" />));
    expect((element.querySelector("select") as HTMLSelectElement).selectedIndex).toBe(1);
    await act(async () => element.querySelector("form")?.requestSubmit());
    expect(api.respondMcpElicitation).toHaveBeenCalledWith("agent", "docs", id, "accept", { name: "", choice: "", tags: [] });
  } finally { await act(async () => root.unmount()); element.remove(); }
});

it("does not show an old session's late response after switching sessions", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const element = document.createElement("div"); document.body.append(element);
  const root = createRoot(element);
  let resolveOld!: (value: unknown) => void;
  const old = new Promise((resolve) => { resolveOld = resolve; });
  const api = { listMcpElicitations: vi.fn((session: string) => session === "old" ? old : Promise.resolve({ requests: [{
    id: "e".repeat(32), server: "new-server", mode: "form", message: "New request",
    schema: { type: "object", properties: {} },
  }] })) } as unknown as EngineApi;
  try {
    await act(async () => root.render(<McpInteraction api={api} sessionId="old" />));
    await act(async () => root.render(<McpInteraction api={api} sessionId="new" />));
    await act(async () => resolveOld({ requests: [{ id: "f".repeat(32), server: "old-server", mode: "form", message: "Old request", schema: {} }] }));
    expect(element.textContent).toContain("New request");
    expect(element.textContent).not.toContain("Old request");
  } finally { await act(async () => root.unmount()); element.remove(); }
});
