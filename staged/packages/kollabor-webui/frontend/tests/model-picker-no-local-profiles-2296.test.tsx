// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { EngineApi, ModelChoice, Session } from "../src/api";
import { SessionPanel } from "../src/components/shell/SessionPanel";

let host: HTMLDivElement;
let root: Root;

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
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
});

test("a remote agent's picker asks its daemon when there are no local profiles", async () => {
  const session = {
    session_id: "remote-2296",
    name: "Koordinator",
    device: "other",
    workspace: "/only/on/the/other/computer",
    profile: "far",
    model: "far-model",
    effort: "max",
    approval_mode: "default",
  } as Session;
  const far: ModelChoice = { profile: "far", provider: "openai", model: "far-model", effort: "max" };
  const api = {
    listModelChoices: vi.fn(async () => ({ choices: [far] })),
    getSessionMcp: vi.fn(async () => ({ servers: {} })),
    listMcpServers: vi.fn(async () => ({ servers: {} })),
    getSessionContext: vi.fn(async () => ({
      used: 0,
      window: 200_000,
      hard_cap: 200_000,
      threshold: 150_000,
      threshold_source: "automatic",
      estimated: true,
      status: "idle",
      source: "daemon" as const,
    })),
    setSessionProfile: vi.fn(async () => session),
  } as unknown as EngineApi;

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
  const modelRow = [...host.querySelectorAll("button")].find((button) => button.getAttribute("aria-label") === "Model");
  await act(async () => {
    modelRow!.click();
  });

  expect(api.listModelChoices).toHaveBeenCalledWith("", false, "remote-2296");
});
