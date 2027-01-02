// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";
import type { EngineApi, Session } from "../src/api";
import { SessionSettings } from "../src/components/panels/SessionSettings";

vi.mock("../src/hooks/use-role-bundles", () => ({ useRoleBundles: () => [] }));
vi.mock("../src/components/panels/VersionsSection", () => ({ VersionsSection: () => null }));
vi.mock("../src/components/shell/ModelPicker", () => ({ ModelPicker: () => null }));
(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
process.env.TZ = "America/Phoenix"; // the line names the person's own time zone, whatever this computer uses
const host = document.createElement("div");
const root = createRoot(host);
afterEach(() => { act(() => root.render(null)); host.remove(); vi.useRealTimers(); });

it("shows the selected remote daemon lifetime, refreshes after restart and clears failures", async () => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2027-01-02T12:00:00Z"));
  const getSessionState = vi.fn()
    .mockResolvedValueOnce({ system: { daemon_pid: 99, daemon_uptime_seconds: 8040 } })
    .mockResolvedValueOnce({ system: { daemon_uptime_seconds: 60 } })
    .mockRejectedValueOnce(new Error("offline"));
  const api = { getSessionState } as unknown as EngineApi;
  document.body.append(host);
  await act(async () => root.render(<SessionSettings api={api} session={{ session_id: "remote", device: "other" } as Session} profiles={[]} onSessionUpdated={() => {}} />));
  expect(getSessionState).toHaveBeenCalledWith("remote");
  expect(host.textContent).toContain("Background process");
  expect(host.textContent).toContain("2 h 14 min");
  expect(host.textContent).toMatch(/Running since January 2, 2027 at 2:46\sAM MST \(2 h 14 min\)/);
  await act(async () => { vi.advanceTimersByTime(60000); });
  expect(host.textContent).toContain("2 h 15 min");
  const refresh = host.querySelector('button[aria-label="Refresh"]') as HTMLButtonElement;
  await act(async () => refresh.click());
  expect(host.textContent).toContain("1 min");
  expect(host.textContent).not.toContain("2 h 15 min");
  await act(async () => refresh.click());
  expect(host.textContent).toContain("No live state available");
  expect(host.textContent).not.toContain("Running since");
});

it("keeps the folder on the page while it asks again", async () => {
  let answer = (_: unknown) => {};
  const getSessionState = vi.fn()
    .mockResolvedValueOnce({ system: { cwd: "/where/it/runs", daemon_uptime_seconds: 60 } })
    .mockImplementationOnce(() => new Promise((resolve) => { answer = resolve; }));
  const api = { getSessionState } as unknown as EngineApi;
  document.body.append(host);
  await act(async () => root.render(<SessionSettings api={api} session={{ session_id: "local", workspace: "/where/it/began" } as Session} profiles={[]} onSessionUpdated={() => {}} />));
  await act(async () => (host.querySelector('button[aria-label="Refresh"]') as HTMLButtonElement).click());
  expect(host.textContent).toContain("Refreshing");
  expect(host.textContent).toContain("runs");
  expect(host.textContent).not.toContain("began");
  await act(async () => answer({ system: { cwd: "/where/it/runs", daemon_uptime_seconds: 120 } }));
  expect(host.textContent).toContain("2 min");
});

it.each([undefined, 0])("reports unavailable start for uptime %s", async (uptime) => {
  const api = { getSessionState: async () => ({ system: { daemon_uptime_seconds: uptime } }) } as unknown as EngineApi;
  document.body.append(host);
  await act(async () => root.render(<SessionSettings api={api} session={{ session_id: "local" } as Session} profiles={[]} onSessionUpdated={() => {}} />));
  expect(host.textContent).toContain("Start time not available");
});
