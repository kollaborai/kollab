// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";
import { NotificationSettingsPanel } from "@/components/panels/NotificationSettings";
import { nativeNotifications, renewNotifications } from "@/phonelink/notifications";
const invoke = vi.hoisted(() => vi.fn());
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
it("does not renew where the phone cannot get notifications", async () => {
  window.__KOLLAB_NOTIFICATIONS__ = { platform: "android", available: async () => false, enable: vi.fn() };
  const api = { phoneNotifications: vi.fn(), savePhoneNotifications: vi.fn() };
  await renewNotifications(api);
  expect(api.phoneNotifications).not.toHaveBeenCalled();
  delete window.__KOLLAB_NOTIFICATIONS__;
});
