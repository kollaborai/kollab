import type { EngineApi } from "@/api";

/** What the native phone app puts on the page (#3536, #3537). An app without it cannot get a notification. */
export type NotificationOpen = { session: string; approval?: string | null; answer?: "allow" | "deny" | null; at?: number | null };

export type NativeNotifications = {
  platform: "ios" | "android";
  /** Android only: false without Google's services or without the project's values in the build (#3537). The page hides its row then. */
  available?(): Promise<boolean>;
  /** Where this phone gets notifications and the key that opens them. The first call asks the person; null is a no. */
  enable(): Promise<{ token: string; key: string } | null>;
  openSettings?(): Promise<void>;
  forget?(): Promise<void>;
  onOpen?(callback: (opened: NotificationOpen) => void): Promise<() => void>;
};

export type NotificationsApi = Pick<EngineApi, "phoneNotifications" | "savePhoneNotifications">;

declare global {
  interface Window {
    __KOLLAB_NOTIFICATIONS__?: NativeNotifications;
  }
}

export function nativeNotifications(): NativeNotifications | null {
  if (window.__KOLLAB_NOTIFICATIONS__) return window.__KOLLAB_NOTIFICATIONS__;
  const app = (window as unknown as { __KOLLAB_APP__?: { notifications?: string } }).__KOLLAB_APP__;
  if (app?.notifications !== "ios" && app?.notifications !== "android") return null;
  return {
    platform: app.notifications,
    ...(app.notifications === "android" ? { async available() { const { invoke } = await import("@tauri-apps/api/core"); return (await invoke<{ available: boolean }>("plugin:kollab-notifications|available")).available; } } : {}),
    async enable() { const { invoke } = await import("@tauri-apps/api/core"); return invoke("plugin:kollab-notifications|enable"); },
    async openSettings() { const { invoke } = await import("@tauri-apps/api/core"); await invoke("plugin:kollab-notifications|open_settings"); },
    async forget() { const { invoke } = await import("@tauri-apps/api/core"); await invoke("plugin:kollab-notifications|forget"); },
    async onOpen(callback) {
      const { invoke, addPluginListener } = await import("@tauri-apps/api/core");
      let pending = Promise.resolve();
      const consume = () => {
        pending = pending.then(async () => {
          const opened = await invoke<NotificationOpen | null>("plugin:kollab-notifications|take_opened");
          if (opened?.session) callback(opened);
        }).catch(() => undefined);
      };
      const listener = await addPluginListener<{ session: string }>("kollab-notifications", "opened", consume);
      consume();
      return () => { void listener.unregister(); };
    },
  };
}

/**
 * Apple and Google change a phone's token now and then, so a phone that is on sends it at every start.
 * A phone whose settings forbid notifications is switched off, so the page never says On for nothing.
 */
export async function renewNotifications(api: NotificationsApi): Promise<void> {
  const native = nativeNotifications();
  if (!native || (native.available && !await native.available())) return;
  const { on, finished, approval, show_text } = await api.phoneNotifications();
  if (!on) return;
  const address = await native.enable();
  await api.savePhoneNotifications(address && { platform: native.platform, ...address, finished, approval, show_text });
}

/** Hold a tap across failed session-list requests; a successful list settles it. */
export function notificationTapQueue(open: (opened: NotificationOpen) => void) {
  let pending: NotificationOpen | null = null;
  return {
    receive(opened: NotificationOpen) { pending = opened; },
    offline() {
      const session = pending;
      pending = null;
      if (session) open(session);
    },
    resolve(sessions: { session_id: string }[]) {
      const session = pending;
      pending = null;
      if (session && sessions.some((item) => item.session_id === session.session)) open(session);
    },
  };
}

/** A notification action is useful for one minute from the press. */
export function notificationAnswerIsFresh(at: number | null | undefined, now = Date.now()): boolean {
  return typeof at === "number" && Number.isFinite(at) && at <= now && now - at <= 60_000;
}

/** Check the action age after the phone is unlocked. */
export async function answerFromNotification<T>(opened: NotificationOpen, unlock: () => Promise<void>, now: () => number, answer: () => Promise<T>): Promise<T | undefined> {
  if (!opened.approval || !opened.answer) return;
  await unlock();
  if (!notificationAnswerIsFresh(opened.at, now())) return;
  return answer();
}
