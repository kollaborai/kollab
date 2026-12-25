// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";
import { NotificationSettingsPanel } from "@/components/panels/NotificationSettings";
import { nativeNotifications } from "@/phonelink/notifications";

const invoke = vi.hoisted(() => vi.fn());
vi.mock("@tauri-apps/api/core", () => ({ invoke, addPluginListener: vi.fn() }));
(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
afterEach(() => { delete (window as unknown as { __KOLLAB_APP__?: unknown }).__KOLLAB_APP__; vi.clearAllMocks(); });

it("routes native commands to the iPhone plugin", async () => {
  (window as unknown as { __KOLLAB_APP__: unknown }).__KOLLAB_APP__ = { notifications: "ios" };
  invoke.mockResolvedValue(null);
  const native = nativeNotifications()!;
  await native.enable();
  await native.openSettings!();
  await native.forget!();
  expect(invoke.mock.calls.map(([name]) => name)).toEqual([
    "plugin:kollab-notifications|enable", "plugin:kollab-notifications|open_settings", "plugin:kollab-notifications|forget",
  ]);
});

it("shows a settings button after permission is denied", async () => {
  const native = { platform: "ios" as const, enable: vi.fn().mockResolvedValue(null), openSettings: vi.fn() };
  const api = { phoneNotifications: vi.fn().mockResolvedValue({ platforms: ["ios"], on: false, finished: true, approval: true, show_text: true }), savePhoneNotifications: vi.fn() };
  const host = document.body.appendChild(document.createElement("div"));
  const root = createRoot(host);
  await act(async () => root.render(<NotificationSettingsPanel api={api} native={native} />));
  await act(async () => (host.querySelector('[role="switch"]') as HTMLElement).click());
  expect(host.textContent).toContain("Notifications are off for Kollab in the iPhone's settings.");
  const button = [...host.querySelectorAll("button")].find((item) => item.textContent === "Open Settings")!;
  await act(async () => button.click());
  expect(native.openSettings).toHaveBeenCalledOnce();
  await act(async () => root.unmount());
  host.remove();
});
