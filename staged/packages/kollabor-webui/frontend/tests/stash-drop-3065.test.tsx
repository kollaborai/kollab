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

it("confirms an enabled deletion and sends the stash identity", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  try {
    await act(async () => { root.render(<StashSelector sessionId="s" workspace="/w" />); });
    const button = host.querySelector<HTMLButtonElement>('button[aria-label^="Delete work"]')!;
    expect(button.disabled).toBe(false);
    await act(async () => button.click());
    const dialog = host.querySelector('[role="dialog"]')!;
    const confirm = Array.from(dialog.querySelectorAll("button")).find((b) => b.textContent?.trim() === "Delete");
    expect(confirm).toBeTruthy();
    await act(async () => confirm!.click());
    expect(engine.calls).toContainEqual(expect.objectContaining({ action: "drop_stash", stashCommit: "a".repeat(40) }));
    expect(host.textContent).not.toContain("Stash deletion is unavailable");
  } finally { act(() => root.unmount()); host.remove(); }
});
