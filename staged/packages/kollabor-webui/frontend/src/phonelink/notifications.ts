import type { EngineApi } from "@/api";

/** What the native phone app puts on the page (#3536, #3537). An app without it cannot get a notification. */
export type NativeNotifications = {
  platform: "ios" | "android";
  /** Where this phone gets notifications and the key that opens them. The first call asks the person; null is a no. */
  enable(): Promise<{ token: string; key: string } | null>;
};

export type NotificationsApi = Pick<EngineApi, "phoneNotifications" | "savePhoneNotifications">;

declare global {
  interface Window {
    __KOLLAB_NOTIFICATIONS__?: NativeNotifications;
  }
}

export function nativeNotifications(): NativeNotifications | null {
  return window.__KOLLAB_NOTIFICATIONS__ ?? null;
}

/**
 * Apple and Google change a phone's token now and then, so a phone that is on sends it at every start.
 * A phone whose settings forbid notifications is switched off, so the page never says On for nothing.
 */
export async function renewNotifications(api: NotificationsApi): Promise<void> {
  const native = nativeNotifications();
  if (!native) return;
  const { on, finished, approval, show_text } = await api.phoneNotifications();
  if (!on) return;
  const address = await native.enable();
  await api.savePhoneNotifications(address && { platform: native.platform, ...address, finished, approval, show_text });
}
