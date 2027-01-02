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

it("consumes a notification received before the listener is ready only once", async () => {
  (window as unknown as { __KOLLAB_APP__: unknown }).__KOLLAB_APP__ = { notifications: "ios" };
  const { addPluginListener } = await import("@tauri-apps/api/core");
  let signal: (() => void) | undefined;
  vi.mocked(addPluginListener).mockImplementation(async (_plugin, _event, callback) => {
    signal = callback as () => void;
    return { unregister: vi.fn() };
  });
  invoke.mockReset().mockResolvedValueOnce({ session: "sess_1" }).mockResolvedValue({ session: null });
  const opened = vi.fn();
  const stop = await nativeNotifications()!.onOpen!(opened);
  signal!();
  await vi.waitFor(() => expect(invoke).toHaveBeenCalledTimes(2));
  expect(opened).toHaveBeenCalledExactlyOnceWith({ session: "sess_1" });
  stop();
});

it("continues erasing when forgetting the native key fails", async () => {
  const forget = vi.fn().mockRejectedValue(new Error("keychain unavailable"));
  const relink = vi.fn();
  window.__KOLLAB_NOTIFICATIONS__ = { platform: "ios", enable: vi.fn(), forget };
  const shell = await import("@/phonelink/loader/app-shell");
  const relinkSpy = vi.spyOn(shell, "appRelink").mockReturnValue(relink);
  const bridgeSpy = vi.spyOn(shell, "phoneAppLinkBridge").mockReturnValue(null);
  vi.stubGlobal("indexedDB", undefined);
  try {
    const { erasePhoneData } = await import("@/phonelink/erase");
    await erasePhoneData(false);
    expect(forget).toHaveBeenCalledOnce();
    expect(relink).toHaveBeenCalledOnce();
  } finally {
    delete window.__KOLLAB_NOTIFICATIONS__;
    relinkSpy.mockRestore();
    bridgeSpy.mockRestore();
    vi.unstubAllGlobals();
  }
});

it("keeps a tap until sessions load and ignores unknown sessions", async () => {
  const { notificationTapQueue } = await import("@/phonelink/notifications");
  const open = vi.fn();
  const queue = notificationTapQueue(open);
  queue.receive({ session: "chat-1" });
  expect(open).not.toHaveBeenCalled();
  queue.resolve([{ session_id: "chat-1" }]);
  queue.resolve([{ session_id: "chat-1" }]);
  expect(open).toHaveBeenCalledExactlyOnceWith({ session: "chat-1" });
  queue.receive({ session: "missing" });
  queue.resolve([{ session_id: "chat-1" }]);
  queue.resolve([{ session_id: "missing" }]);
  expect(open).toHaveBeenCalledTimes(1);
});
