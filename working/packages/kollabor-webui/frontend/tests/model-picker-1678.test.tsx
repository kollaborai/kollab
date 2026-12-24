// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { EngineApi, ModelChoice, Profile, Session } from "../src/api";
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

test("the current model row opens the picker and applies a selected model", async () => {
  const profiles: Profile[] = [
    { name: "Claude Code", provider: "acp", model: "claude-sonnet-4", effort: "high" },
    { name: "OpenAI", provider: "openai", model: "gpt-6-luna", effort: "medium" },
  ];
  const session = {
    session_id: "session-1678",
    name: "Chat",
    workspace: "/workspace",
    profile: "Claude Code",
    model: "claude-sonnet-4",
    effort: "high",
    approval_mode: "default",
  } as Session;
  const selected: ModelChoice = {
    profile: "OpenAI",
    provider: "openai",
    model: "gpt-6-luna",
    effort: "max",
  };
  const updated = { ...session, profile: selected.profile, model: selected.model, effort: selected.effort };
  const setSessionProfile = vi.fn(async () => updated);
  const api = {
    listModelChoices: vi.fn(async () => ({ choices: [selected] })),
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
    setSessionProfile,
  } as unknown as EngineApi;
  const onSessionUpdated = vi.fn();

  await act(async () => {
    root.render(
      <SessionPanel
        api={api}
        session={session}
        profiles={profiles}
        pool={[]}
        onStatus={() => {}}
        onSessionUpdated={onSessionUpdated}
        onOpenSettings={() => {}}
        onHistoryCleared={async () => {}}
        view="chat"
        onViewChange={() => {}}
        sheetOpen={false}
        onSheetOpenChange={() => {}}
      />,
    );
  });

  const modelRow = [...host.querySelectorAll("button")].find(
    (button) => button.getAttribute("aria-label") === "Model",
  );
  expect(modelRow, "the current model is presented as one named row").toBeTruthy();
  expect(modelRow!.getAttribute("aria-description")).toContain("claude-sonnet-4");
  expect(modelRow!.textContent).toContain("claude-sonnet-4");
  expect(modelRow!.textContent).toContain("high");
  expect(modelRow!.textContent).toContain("Claude Code");

  await act(async () => {
    modelRow!.click();
  });
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
  expect(document.body.querySelector('[role="listbox"][aria-label="Models"]')).toBeTruthy();
  expect(api.listModelChoices).toHaveBeenCalledWith("/workspace");
  await act(async () => {
    (document.body.querySelector('button[aria-label="OpenAI"]') as HTMLButtonElement).click();
  });

  const option = [...document.body.querySelectorAll('[role="option"]')].find((element) =>
    element.textContent?.includes("gpt-6-luna") && element.textContent.includes("max"),
  );
  expect(option, `the API-provided model choice is available: ${document.body.textContent}`).toBeTruthy();
  await act(async () => {
    (option as HTMLButtonElement).click();
  });

  expect(setSessionProfile).toHaveBeenCalledWith("session-1678", "OpenAI", "gpt-6-luna", "max");
  expect(onSessionUpdated).toHaveBeenCalledWith(updated);
}, 15_000);
