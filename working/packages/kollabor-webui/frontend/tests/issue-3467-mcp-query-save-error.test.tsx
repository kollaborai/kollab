// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import { ApiError, type EngineApi } from "@/api";
import { McpSettings } from "@/components/panels/McpSettings";

it("explains how to recover when protected query storage is unavailable", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const element = document.createElement("div");
  document.body.append(element);
  const root = createRoot(element);
  const api = {
    listMcpServers: vi.fn().mockResolvedValue({ servers: { docs: { type: "http", url: "https://example.com/mcp" } } }),
    updateMcpServer: vi.fn().mockRejectedValue(new ApiError("unavailable", 503, {
      detail: "Could not securely store the MCP URL query",
    })),
  } as unknown as EngineApi;
  try {
    await act(async () => root.render(<McpSettings api={api} />));
    await act(async () => [...element.querySelectorAll("button")].find((button) => button.textContent === "Edit")?.click());
    await act(async () => element.querySelector("form")?.requestSubmit());
    expect(element.textContent).toContain("Unlock credential storage and try again");
    expect(element.querySelector("form")).not.toBeNull();
  } finally {
    await act(async () => root.unmount());
    element.remove();
  }
});
