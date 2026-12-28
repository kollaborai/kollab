// @vitest-environment jsdom
import { act, type ReactElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const engine = vi.hoisted(() => ({
  statusCount: 0,
  staleStatus: null as (() => void) | null,
}));

const status = (staged: boolean) => ({
  files: [{ path: "file.txt", name: "file.txt", statusCode: staged ? "A " : " M", staged, unstaged: !staged, untracked: false }],
});

vi.mock("@/lib/code-fetch", () => ({
  OUTDATED_NOTICE: "outdated",
  codeFetch: async (_url: string, init?: RequestInit) => {
    const body = JSON.parse(String(init?.body)) as { action: string };
    if (body.action === "status") {
      engine.statusCount += 1;
      if (engine.statusCount === 2) {
        return await new Promise<Response>((resolve) => {
          engine.staleStatus = () => resolve(new Response(JSON.stringify({ success: true, data: status(false) })));
        });
      }
      return new Response(JSON.stringify({ success: true, data: status(engine.statusCount >= 3) }));
    }
    if (body.action === "stage") {
      return new Response(JSON.stringify({ success: true, data: { ok: true, status: status(true) } }));
    }
    return new Response(JSON.stringify({ success: true, data: { branches: [], current: "main", entries: [] } }));
  },
  unwrapCodeData: <T,>(payload: unknown) => (payload as { data: T }).data,
}));

import { GitPanel } from "@/components/code/git/git-panel";

const daemonNotice = { notice: null, fallbackName: "", busy: false, onRestart: () => {} };
let host: HTMLDivElement;
let root: Root;

async function mount(element: ReactElement): Promise<void> {
  await act(async () => {
    root.render(element);
    await Promise.resolve();
    await Promise.resolve();
  });
}

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  Object.defineProperty(document, "hidden", { configurable: true, value: false });
  engine.statusCount = 0;
  engine.staleStatus = null;
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.useRealTimers();
});

describe("Git status poll ordering", () => {
  it("does not let a slow status poll overwrite a newer stage result", async () => {
    vi.useFakeTimers();
    await mount(
      <GitPanel
        sessionId="s1"
        workspace="/w"
        active
        daemonNotice={daemonNotice}
        onOpenFile={() => {}}
        onOpenDiff={() => {}}
      />,
    );
    expect(host.textContent).toContain("Changes");

    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000);
    });
    expect(engine.statusCount).toBe(2);

    await act(async () => {
      const row = host.querySelector('[title="file.txt"]');
      row?.dispatchEvent(new MouseEvent("mouseover", { bubbles: true }));
      await Promise.resolve();
    });
    await act(async () => {
      host.querySelector<HTMLButtonElement>('[title="Stage file"]')?.click();
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(host.textContent).toContain("Staged");

    await act(async () => {
      engine.staleStatus?.();
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(host.textContent).toContain("Staged");
    expect(host.textContent).not.toContain("Unstaged");
  });
});
