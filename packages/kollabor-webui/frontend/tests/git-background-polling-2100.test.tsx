// @vitest-environment jsdom
import { act, type ReactElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const engine = vi.hoisted(() => ({ actions: [] as string[] }));

vi.mock("@/lib/code-fetch", () => ({
  OUTDATED_NOTICE: "outdated",
  codeFetch: async (_url: string, init?: RequestInit) => {
    const body = JSON.parse(String(init?.body)) as { action: string };
    engine.actions.push(body.action);
    const data = body.action === "status" ? { files: [] } : body.action === "log" ? { entries: [] } : { branches: [], current: "main" };
    return new Response(JSON.stringify({ success: true, data }), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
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
  });
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
  });
}

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  Object.defineProperty(document, "hidden", { configurable: true, value: false });
  engine.actions = [];
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
});

describe("Git background polling", () => {
  it("does not request Git data while the containing Code view is inactive", async () => {
    const props = {
      sessionId: "s1",
      workspace: "/w",
      daemonNotice,
      onOpenFile: () => {},
      onOpenDiff: () => {},
      active: false,
    };
    await mount(<GitPanel {...props} />);

    expect(engine.actions).toEqual([]);
  });

  it("does not request Git data while the browser document is hidden", async () => {
    Object.defineProperty(document, "hidden", { configurable: true, value: true });
    const props = {
      sessionId: "s1",
      workspace: "/w",
      daemonNotice,
      onOpenFile: () => {},
      onOpenDiff: () => {},
      active: true,
    };
    await mount(<GitPanel {...props} />);

    expect(engine.actions).toEqual([]);
  });

  it("loads git log only after the Log tab is selected", async () => {
    const props = {
      sessionId: "s1",
      workspace: "/w",
      daemonNotice,
      onOpenFile: () => {},
      onOpenDiff: () => {},
      active: true,
    };
    await mount(<GitPanel {...props} />);
    expect(engine.actions).not.toContain("log");

    await act(async () => {
      host.querySelector<HTMLButtonElement>('button[title="Log"]')?.click();
      await Promise.resolve();
    });
    expect(engine.actions).toContain("log");
  });
});
