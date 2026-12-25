// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";
import type { EngineApi, Session } from "@/api";
import { PanelHost } from "@/components/panels/PanelHost";
import { NotificationSettingsPanel } from "@/components/panels/NotificationSettings";
import { nativeNotifications } from "@/phonelink/notifications";
const invoke = vi.hoisted(() => vi.fn());
vi.mock("@/hooks/use-mobile", () => ({ useIsMobile: () => false }));
vi.mock("@tauri-apps/api/core", () => ({ invoke, addPluginListener: vi.fn() }));
(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
afterEach(() => { delete (window as unknown as { __KOLLAB_APP__?: unknown }).__KOLLAB_APP__; vi.clearAllMocks(); });
it("uses the Android plugin and checks availability", async () => {
  (window as unknown as { __KOLLAB_APP__: unknown }).__KOLLAB_APP__ = { notifications: "android" };
  invoke.mockResolvedValue({ available: true });
  const native = nativeNotifications()!;
  expect(native.platform).toBe("android");
  expect(await native.available!()).toBe(true);
  expect(invoke).toHaveBeenCalledWith("plugin:kollab-notifications|available");
});
it("offers phone settings when permission is denied", async () => {
  const native = { platform: "android" as const, enable: vi.fn().mockResolvedValue(null), openSettings: vi.fn() };
  const api = { phoneNotifications: vi.fn().mockResolvedValue({ platforms: ["android"], on: false, finished: true, approval: true, show_text: true }), savePhoneNotifications: vi.fn() };
  const host = document.body.appendChild(document.createElement("div"));
  const root = createRoot(host);
  await act(async () => root.render(<NotificationSettingsPanel api={api} native={native} />));
  await act(async () => (host.querySelector('[role="switch"]') as HTMLElement).click());
  expect(host.textContent).toContain("Notifications are off for Kollab in the phone's settings.");
  expect(host.textContent).toContain("Open Settings");
  await act(async () => root.unmount());
  host.remove();
});

for (const result of [true, false]) {
  it.skipIf(!__KOLLAB_STORE_BUILD__)(`shows the row only after availability resolves ${result}`, async () => {
    let answer!: (available: boolean) => void;
    window.__KOLLAB_NOTIFICATIONS__ = {
      platform: "android",
      available: () => new Promise((resolve) => { answer = resolve; }),
      enable: async () => null,
    };
    const host = document.body.appendChild(document.createElement("div"));
    const root = createRoot(host);
    await act(async () => root.render(<PanelHost
      api={{} as EngineApi} session={{ session_id: "" } as Session} profiles={[]}
      open onOpenChange={() => {}} tab="sidebar" onTabChange={() => {}}
      intent={null} onChanged={() => {}} onSessionUpdated={() => {}}
    />));
    const row = () => [...document.querySelectorAll("nav button")].find((button) => button.textContent?.trim() === "Notifications");
    expect(row()).toBeUndefined();
    await act(async () => answer(result));
    expect(Boolean(row())).toBe(result);
    await act(async () => root.unmount());
    host.remove();
    delete window.__KOLLAB_NOTIFICATIONS__;
  });
}
