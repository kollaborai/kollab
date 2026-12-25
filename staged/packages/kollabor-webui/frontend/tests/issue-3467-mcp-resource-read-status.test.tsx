// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { McpPrimitiveBrowser } from "@/components/panels/McpPrimitiveBrowser";

it.each([
  [false, "Resource updates could not be verified", false],
  [true, "Server content changed. Refresh before using it.", true],
])("reports read monitoring and stale results immediately (%s)", async (changed, text, disabled) => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const element = document.createElement("div");
  document.body.append(element);
  const root = createRoot(element);
  const api = { accessMcpPrimitive: vi.fn()
    .mockResolvedValueOnce({ items: [{ name: "Guide", uri: "docs://guide" }] })
    .mockResolvedValueOnce({ contents: [{ uri: "docs://guide", text: "hello" }],
      _kollab_resource_monitoring: false, _kollab_content_changed: changed }) } as unknown as EngineApi;
  try {
    await act(async () => root.render(<McpPrimitiveBrowser api={api} sessionId="agent" server="docs" capabilities={["resources"]} />));
    await act(async () => [...element.querySelectorAll("button")].find((button) => button.textContent === "List Resources")?.click());
    await act(async () => [...element.querySelectorAll("button")].find((button) => button.textContent === "Read")?.click());
    expect(element.textContent).toContain(text);
    const add = [...element.querySelectorAll("button")].find((button) => button.textContent === "Add to Draft");
    expect(add?.disabled).toBe(disabled);
    expect(element.textContent).not.toContain("_kollab_resource_monitoring");
  } finally {
    await act(async () => root.unmount());
    element.remove();
  }
});
