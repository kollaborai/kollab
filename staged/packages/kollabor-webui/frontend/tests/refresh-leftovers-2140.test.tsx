// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EngineApi, Session } from "@/api";
import { LearnPage } from "@/components/learn/LearnPage";
import { SessionPanel } from "@/components/shell/SessionPanel";
import { LEARN_TOPICS } from "@/learn/catalog";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let host: HTMLDivElement;
let root: Root;

beforeEach(() => {
  Object.defineProperty(HTMLElement.prototype, "scrollTo", { configurable: true, value: () => {} });
  window.matchMedia = ((query: string) => ({
    matches: false,
    media: query,
    onchange: null,
    addEventListener: () => {},
    removeEventListener: () => {},
    addListener: () => {},
    removeListener: () => {},
    dispatchEvent: () => false,
  })) as typeof window.matchMedia;
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.useRealTimers();
});

describe("Learn topic icons (#2140)", () => {
  it("shows each topic's icon in its list row and heading", async () => {
    for (const topic of LEARN_TOPICS) {
      await act(async () => {
        root.render(
          <LearnPage
            route={{ kind: "topic", topicId: topic.id }}
            onNavigate={() => {}}
            onExit={() => {}}
          />,
        );
      });

      const row = [...host.querySelectorAll("nav button")].find((button) =>
        button.textContent?.includes(topic.id === "networks" ? "Connect" : topic.title),
      );
      const heading = host.querySelector("h1");
      const rowIcon = row?.querySelector("svg");
      const headingIcon = heading?.querySelector("svg");
      expect(rowIcon, `${topic.id} list icon`).toBeTruthy();
      expect(headingIcon, `${topic.id} heading icon`).toBeTruthy();
      expect(rowIcon?.innerHTML, `${topic.id} uses the same icon in both places`).toBe(headingIcon?.innerHTML);
    }
  }, 20_000);
});

describe("session panel refresh leftovers (#2140)", () => {
  it("shows the context hover card while retaining click and threshold dragging", async () => {
    vi.useFakeTimers();
    const api = {
      getSessionContext: vi.fn(async () => ({
        used: 62_000,
        window: 200_000,
        hard_cap: 200_000,
        threshold: 150_000,
        threshold_source: "session",
        estimated: false,
        status: "idle",
        source: "daemon" as const,
        enabled: true,
      })),
      setContextThreshold: vi.fn(async (_id: string, threshold: number | null) => ({
        used: 62_000,
        window: 200_000,
        hard_cap: 200_000,
        threshold,
        threshold_source: "session",
        estimated: false,
        status: "idle",
        source: "daemon" as const,
        enabled: true,
      })),
      getSessionMcp: vi.fn(async () => ({ servers: {} })),
      listMcpServers: vi.fn(async () => ({ servers: {} })),
    } as unknown as EngineApi;
    const session = {
      session_id: "s1",
      name: "chat",
      identity: "lapis",
      workspace: "/work",
      approval_mode: "default",
    } as Session;

    await act(async () => {
      root.render(
        <SessionPanel
          api={api}
          session={session}
          profiles={[]}
          pool={[]}
          onStatus={() => {}}
          onSessionUpdated={() => {}}
          onOpenSettings={() => {}}
          onHistoryCleared={async () => {}}
          view="chat"
          onViewChange={() => {}}
          sheetOpen={false}
          onSheetOpenChange={() => {}}
        />,
      );
    });
    await act(async () => {});

    const contextRow = host.querySelector<HTMLButtonElement>('[aria-label="Context: 62k / 200k"]');
    expect(contextRow).toBeTruthy();
    await act(async () => {
      const hover = new MouseEvent("pointerover", { bubbles: true });
      Object.defineProperty(hover, "pointerType", { value: "mouse" });
      contextRow!.dispatchEvent(hover);
      contextRow!.dispatchEvent(new MouseEvent("pointermove", { bubbles: true }));
      await vi.advanceTimersByTimeAsync(250);
    });
    expect(document.body.textContent).toContain("How full this agent's context window is and when it compacts.");
    // The hover card's trigger is the row's wrapper. A display: contents wrapper has no box, so the card was placed
    // at the top-left corner of the window instead of beside the row.
    const trigger = contextRow!.parentElement!;
    expect(trigger.getAttribute("data-state")).toBe("open");
    expect(trigger.classList.contains("contents")).toBe(false);

    await act(async () => contextRow!.click());
    const slider = host.querySelector<HTMLElement>('[role="slider"][aria-label="Compaction threshold"]');
    expect(slider).toBeTruthy();
    expect(slider?.getAttribute("aria-valuenow")).toBe("150000");

    const bar = slider!.parentElement!;
    vi.spyOn(bar, "getBoundingClientRect").mockReturnValue({
      x: 0, y: 0, left: 0, right: 100, top: 0, bottom: 12, width: 100, height: 12, toJSON: () => ({}),
    });
    Object.defineProperty(bar, "setPointerCapture", { configurable: true, value: () => {} });
    const pointer = (type: string, clientX: number) => {
      const event = new MouseEvent(type, { bubbles: true, clientX });
      Object.defineProperty(event, "pointerId", { value: 1 });
      return event;
    };
    await act(async () => {
      bar.dispatchEvent(pointer("pointerdown", 100));
      bar.dispatchEvent(pointer("pointermove", 125));
      bar.dispatchEvent(pointer("pointerup", 125));
    });
    expect(slider?.getAttribute("aria-valuenow")).not.toBe("150000");
  });

  it("shows the working shortcut on the view hover card", async () => {
    vi.useFakeTimers();
    const api = {
      getSessionContext: vi.fn(async () => ({
        used: 62_000,
        window: 200_000,
        hard_cap: 200_000,
        threshold: 150_000,
        threshold_source: "automatic",
        estimated: true,
        status: "idle",
        source: "daemon" as const,
      })),
      getSessionMcp: vi.fn(async () => ({ servers: {} })),
      listMcpServers: vi.fn(async () => ({ servers: {} })),
    } as unknown as EngineApi;
    const session = { session_id: "s1", name: "chat", workspace: "/work", approval_mode: "default" } as Session;
    await act(async () => {
      root.render(
        <SessionPanel
          api={api}
          session={session}
          profiles={[]}
          pool={[]}
          onStatus={() => {}}
          onSessionUpdated={() => {}}
          onOpenSettings={() => {}}
          onHistoryCleared={async () => {}}
          view="chat"
          onViewChange={() => {}}
          sheetOpen={false}
          onSheetOpenChange={() => {}}
        />,
      );
    });
    const terminal = host.querySelector<HTMLButtonElement>('[data-testid="terminal-tab"]');
    expect(terminal).toBeTruthy();
    await act(async () => {
      const hover = new MouseEvent("pointerover", { bubbles: true });
      Object.defineProperty(hover, "pointerType", { value: "mouse" });
      terminal!.dispatchEvent(hover);
      terminal!.dispatchEvent(new MouseEvent("pointermove", { bubbles: true }));
      await vi.advanceTimersByTimeAsync(250);
    });
    expect(document.body.textContent).toContain("⌃`");
  });
});
