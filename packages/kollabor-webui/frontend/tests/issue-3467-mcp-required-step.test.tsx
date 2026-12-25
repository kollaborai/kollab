// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { McpPrimitiveBrowser } from "@/components/panels/McpPrimitiveBrowser";

it("shows an actionable external-step message when a resource needs a retry", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const element = document.createElement("div"); document.body.append(element);
  const root = createRoot(element);
  const access = vi.fn().mockResolvedValueOnce({ items: [{ name: "Report", uri: "file:///report" }] })
    .mockResolvedValueOnce({ error: "Complete the external interaction, then ask to retry this MCP request." });
  const api = { accessMcpPrimitive: access } as unknown as EngineApi;
  try {
    await act(async () => root.render(<McpPrimitiveBrowser api={api} sessionId="agent" server="docs" capabilities={["resources"]} />));
    await act(async () => [...element.querySelectorAll("button")].find((button) => button.textContent === "List Resources")?.click());
    await act(async () => [...element.querySelectorAll("button")].find((button) => button.textContent === "Read")?.click());
    expect(element.querySelector('[role="alert"]')?.textContent).toContain("retry");
    expect(element.textContent).not.toContain("This result has no text content");
  } finally { await act(async () => root.unmount()); element.remove(); }
});
