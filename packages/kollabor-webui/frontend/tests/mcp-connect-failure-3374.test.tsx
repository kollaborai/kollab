// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { EngineApi, Session } from "@/api";
import { SessionPanel } from "@/components/shell/SessionPanel";
import { TooltipProvider } from "@/components/ui/tooltip";

vi.setConfig({ testTimeout: 60_000, hookTimeout: 60_000 }); // they only end a hang
(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let host: HTMLDivElement;
let root: Root;
const onStatus = vi.fn();
const connectMcp = vi.fn();
const disconnectMcp = vi.fn();
let running: boolean; // what the session says about its server
let configured: object; // the servers in the settings

const show = (session_id: string) => act(async () => {
  const api = {
    connectMcp, disconnectMcp,
    getSessionMcp: vi.fn(async () => ({
      servers: { memory: running ? { status: "connected", tools: ["remember"] } : { status: "disconnected", error: "Connection not attempted or failed" } },
    })),
    listMcpServers: vi.fn(async () => ({ servers: configured })),
    getSessionContext: vi.fn(async () => ({
      used: 1, window: 100, hard_cap: 100, threshold: 75, threshold_source: "automatic", estimated: true, status: "idle", source: "daemon",
    })),
  } as unknown as EngineApi;
  const noop = () => {};
  root.render(
    <TooltipProvider>
      <SessionPanel
        api={api} session={{ session_id, name: "chat", workspace: "/work", approval_mode: "default" } as Session} profiles={[]} pool={[]}
        onStatus={onStatus} onSessionUpdated={noop} onOpenSettings={noop} onHistoryCleared={async () => {}}
        view="chat" onViewChange={noop} sheetOpen={false} onSheetOpenChange={noop}
      />
    </TooltipProvider>,
  );
});

const openWindow = () => act(async () => [...host.querySelectorAll("button")].find((item) => item.textContent?.includes("MCP Servers"))!.click());

beforeEach(async () => {
  window.matchMedia = ((media: string) => ({ matches: false, media, addEventListener() {}, removeEventListener() {} })) as unknown as typeof window.matchMedia;
  for (const mock of [onStatus, connectMcp, disconnectMcp]) mock.mockReset();
  running = false;
  configured = { memory: {} };
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  await show("s1");
  await openWindow();
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});

const window_ = () => document.querySelector('[role="dialog"]')!;
const button = (name: string) => [...window_().querySelectorAll("button")].find((item) => item.textContent?.trim() === name);
const failure = () => window_().querySelector('[role="alert"]')?.textContent;

it("shows that it is working, then why the server did not start (#3374)", async () => {
  let answer = (_value: object) => {};
  connectMcp.mockReturnValueOnce(new Promise((resolve) => { answer = resolve; }));
  await act(async () => button("Connect")!.click());
  expect(button("Connecting…")!.disabled).toBe(true);

  await act(async () => answer({ ok: true, status: "enabled", error: "This computer is missing npx or a program that it needs. npx is part of Node.js." }));
  expect(failure()).toBe("Did not start. This computer is missing npx or a program that it needs. npx is part of Node.js.");
  expect(window_().textContent).toContain("Offline");
  expect(window_().textContent).not.toContain("Connection not attempted or failed"); // the reason says more
  expect(onStatus).not.toHaveBeenCalledWith(expect.stringMatching(/: connected/));

  // The next try takes the line away, and only a server that is connected is called connected.
  connectMcp.mockImplementationOnce(async () => { running = true; return { ok: true, status: "connected", error: "" }; });
  await act(async () => button("Connect")!.click());
  expect(failure()).toBeUndefined();
  expect(window_().textContent).toContain("Connected");
  expect(onStatus).toHaveBeenLastCalledWith("memory: connected");
});

it("shows it for each server that is starting", async () => {
  configured = { memory: {}, search: {} };
  await show("s2");
  await openWindow();
  const answers: ((value: object) => void)[] = [];
  connectMcp.mockImplementation(() => new Promise((resolve) => { answers.push(resolve); }));
  await act(async () => button("Connect")!.click());
  await act(async () => button("Connect")!.click());
  expect(connectMcp.mock.calls.map((call) => call[1])).toEqual(["memory", "search"]);
  expect(button("Connect")).toBeUndefined();

  await act(async () => answers[1]({ ok: true, status: "enabled", error: "" }));
  expect(button("Connecting…")!.disabled).toBe(true); // memory
  expect(button("Connect")!.disabled).toBe(false); // search
});

it("says so without a reason, and for a request that fails", async () => {
  connectMcp.mockResolvedValueOnce({ ok: true, status: "enabled" }); // an engine that gives no reason
  await act(async () => button("Connect")!.click());
  expect(failure()).toBe("Did not start.");
  connectMcp.mockRejectedValueOnce(new Error("The computer cannot be reached."));
  await act(async () => button("Connect")!.click());
  expect(failure()).toBe("The computer cannot be reached.");
});

it("names what it does while a server is disconnected", async () => {
  running = true;
  await show("s2");
  let done = () => {};
  disconnectMcp.mockReturnValueOnce(new Promise<object>((resolve) => { done = () => { running = false; resolve({ ok: true }); }; }));
  await act(async () => button("Disconnect")!.click());
  expect(button("Disconnecting…")!.disabled).toBe(true);
  await act(async () => done());
  expect(onStatus).toHaveBeenLastCalledWith("memory: disconnected");
  expect(failure()).toBeUndefined();
});

it("shows no old line when the window is opened again", async () => {
  connectMcp.mockResolvedValueOnce({ ok: true, status: "enabled", error: "It gave no answer when it started. Kollab waits up to 15 seconds." });
  await act(async () => button("Connect")!.click());
  running = true; // started from another window since
  await openWindow();
  expect(failure()).toBeUndefined();
  expect(window_().textContent).toContain("Connected");
});

it("keeps the line with the chat it belongs to", async () => {
  connectMcp.mockResolvedValueOnce({ ok: true, status: "enabled", error: "It gave no answer when it started. Kollab waits up to 15 seconds." });
  await act(async () => button("Connect")!.click());
  expect(failure()).toContain("It gave no answer");
  await show("s2");
  expect(failure()).toBeUndefined();
});
