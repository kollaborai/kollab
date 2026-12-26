// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";

const engine = vi.hoisted(() => ({ calls: [] as Array<Record<string, string>> }));
vi.mock("@/lib/code-fetch", () => ({
  codeFetch: async (_url: string, init: RequestInit) => {
    const body = JSON.parse(String(init.body));
    engine.calls.push(body);
    const data = body.action === "list_stashes"
      ? { stashes: [{ id: "0", branch: "main", message: "work", date: "today", commitHash: "a".repeat(40) }] }
      : { ok: true };
    return new Response(JSON.stringify({ success: true, data }));
  },
  unwrapCodeData: <T,>(payload: unknown) => (payload as { data: T }).data,
}));
import { StashSelector } from "@/components/code/git/stash-selector";

it("labels every visible icon button with a tooltip", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  try {
    await act(async () => { root.render(<StashSelector sessionId="s" workspace="/w" />); });
    const buttons = Array.from(host.querySelectorAll<HTMLButtonElement>("button[aria-label]"));
    expect(buttons.length).toBeGreaterThanOrEqual(4);
    for (const button of buttons) expect(button.title, button.getAttribute("aria-label") ?? "").not.toBe("");
  } finally { act(() => root.unmount()); host.remove(); }
});
