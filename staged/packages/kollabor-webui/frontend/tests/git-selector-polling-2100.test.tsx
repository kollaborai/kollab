// @vitest-environment jsdom
import { act, type ReactElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const engine = vi.hoisted(() => ({ actions: [] as string[] }));

vi.mock("@/lib/code-fetch", () => ({
  codeFetch: async (_url: string, init?: RequestInit) => {
    const body = JSON.parse(String(init?.body)) as { action: string };
    engine.actions.push(body.action);
    const data = body.action === "list_branches"
      ? { branches: [], current: "main" }
      : { stashes: [] };
    return new Response(JSON.stringify({ success: true, data }), { status: 200 });
  },
  unwrapCodeData: <T,>(payload: unknown) => (payload as { data: T }).data,
}));

import { BranchSelector } from "@/components/code/git/branch-selector";
import { StashSelector } from "@/components/code/git/stash-selector";

let host: HTMLDivElement;
let root: Root;

async function mount(element: ReactElement): Promise<void> {
  await act(async () => {
    root.render(element);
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

describe("Git selector polling", () => {
  it("does not fetch branches or stashes when the containing Git view is inactive", async () => {
    await mount(
      <>
        <BranchSelector sessionId="s1" workspace="/w" active={false} />
        <StashSelector sessionId="s1" workspace="/w" active={false} />
      </>,
    );

    expect(engine.actions).toEqual([]);
  });

  it("does not fetch branches or stashes while the browser document is hidden", async () => {
    Object.defineProperty(document, "hidden", { configurable: true, value: true });
    await mount(
      <>
        <BranchSelector sessionId="s1" workspace="/w" />
        <StashSelector sessionId="s1" workspace="/w" />
      </>,
    );

    expect(engine.actions).toEqual([]);
  });
});
