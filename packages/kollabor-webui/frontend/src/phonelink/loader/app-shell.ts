// The Tauri phone shell supplies `relink`; the store loader adds the live
// PhoneLink status/actions after it creates the transport.
export const PHONE_LINK_STATE_EVENT = "kollab-phonelink-state";

export type PhoneComputer = { name: string | null; lastSeen: number | null };
export type PhoneAppLinkBridge = {
  getState(): { online: boolean; computer: PhoneComputer };
  unpair(): Promise<void>;
  closeTransport(): void;
};

type AppShell = {
  relink?: unknown;
  phoneLink?: PhoneAppLinkBridge;
};

function appShell(): AppShell | undefined {
  return (globalThis as { __KOLLAB_APP__?: AppShell }).__KOLLAB_APP__;
}

/** The phone app's relink action, or null outside the app. */
export function appRelink(): (() => void) | null {
  const app = appShell();
  const relink = app?.relink;
  return typeof relink === "function" ? () => void relink.call(app) : null;
}

export function phoneAppLinkBridge(): PhoneAppLinkBridge | null {
  const bridge = appShell()?.phoneLink;
  return bridge && typeof bridge.getState === "function" &&
    typeof bridge.unpair === "function" &&
    typeof bridge.closeTransport === "function"
    ? bridge
    : null;
}

export function setPhoneAppLinkBridge(bridge: PhoneAppLinkBridge): void {
  const app = appShell() ?? {};
  app.phoneLink = bridge;
  (globalThis as { __KOLLAB_APP__?: AppShell }).__KOLLAB_APP__ = app;
  notifyPhoneAppLinkState();
}

export function notifyPhoneAppLinkState(): void {
  if (typeof window !== "undefined")
    window.dispatchEvent(new Event(PHONE_LINK_STATE_EVENT));
}
