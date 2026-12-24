// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { PhoneLinkPanel } from "@/components/panels/PhoneLinkPanel";
import { TooltipProvider } from "@/components/ui/tooltip";
import { PhoneTransport, phoneIdentity } from "../src/phonelink/phone-transport";

const IDENTITY = "kollab.phonelink.identity.v1";
const PENDING = "kollab.phonelink.pending.v1";

type BridgeState = { online: boolean; computer: { name: string | null; lastSeen: number | null } };
type TestBridge = {
  state: BridgeState;
  unpair: ReturnType<typeof vi.fn>;
  closeTransport: ReturnType<typeof vi.fn>;
  getState: () => BridgeState;
  relink: ReturnType<typeof vi.fn>;
};

function storageHarness(bridgeState: BridgeState) {
  const steps: string[] = [];
  const deletedDatabases: string[] = [];
  const deletedCaches: string[] = [];
  const bridge: TestBridge = {
    state: bridgeState,
    unpair: vi.fn(async () => { steps.push("unpair"); }),
    closeTransport: vi.fn(() => { steps.push("close"); }),
    getState: () => bridgeState,
    relink: vi.fn(() => { steps.push("relink"); }),
  };
  const databases = [
    "kollab-phonelink-keys",
    "kollab-phonelink-app",
    "kollab-chat-rows-v1",
    "kollab:webui:composer-attachments:v1",
    "kollab-future-store",
    "unrelated-database",
  ];
  const indexedDb = {
    databases: async () => databases.map((name) => ({ name })),
    deleteDatabase: (name: string) => {
      deletedDatabases.push(name);
      steps.push(`db:${name}`);
      const request: { onsuccess?: () => void; onerror?: () => void; onblocked?: () => void } = {};
      queueMicrotask(() => request.onsuccess?.());
      return request;
    },
  };
  const cacheStorage = {
    keys: async () => ["kollab-phone-app"],
    delete: async (name: string) => {
      deletedCaches.push(name);
      steps.push(`cache:${name}`);
      return true;
    },
  };
  (globalThis as Record<string, unknown>).__KOLLAB_APP__ = {
    relink: bridge.relink,
    phoneLink: bridge,
  };
  vi.stubGlobal("indexedDB", indexedDb);
  vi.stubGlobal("caches", cacheStorage);
  localStorage.clear();
  sessionStorage.clear();
  localStorage.setItem(IDENTITY, JSON.stringify({ id: "saved-phone" }));
  sessionStorage.setItem(PENDING, JSON.stringify({ id: "pending-phone" }));
  sessionStorage.setItem("other-session-value", "value");
  return { bridge, steps, deletedDatabases, deletedCaches };
}

async function mountPhonePanel(bridgeState: BridgeState) {
  window.history.replaceState(null, "", "/relay/v1/phone/computer/");
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  // The phone also manages PhoneLink below its Paired Computer section (#3081).
  const api = {
    phoneLinkState: vi.fn(async () => ({ state: "ready", message: "", network: "", device: "", phones: [] })),
  } as unknown as EngineApi;
  await act(async () => {
    root.render(
      <TooltipProvider>
        <PhoneLinkPanel api={api} onOpenNetwork={() => undefined} />
      </TooltipProvider>,
    );
  });
  return { host, root, bridgeState };
}

async function clickButton(name: string) {
  const button = [...document.querySelectorAll("button")].find(
    (item) => item.textContent?.trim() === name,
  );
  if (!button) throw new Error(`Missing button: ${name}`);
  await act(async () => button.click());
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  delete (globalThis as Record<string, unknown>).__KOLLAB_APP__;
  window.history.replaceState(null, "", "/");
  document.body.replaceChildren();
  localStorage.clear();
  sessionStorage.clear();
});

describe("store phone self-unpair (#2156)", () => {
  it("sends an empty authenticated request instead of a caller-chosen phone id", async () => {
    const transport = { request: vi.fn().mockResolvedValue({ revoked: true }) };
    const unpair = PhoneTransport.prototype.unpair as unknown as (
      this: typeof transport,
    ) => Promise<void>;

    await unpair.call(transport);

    expect(transport.request).toHaveBeenCalledWith(
      "phone_unpair",
      {},
      undefined,
      10_000,
    );
  });

  it("revokes online, erases every Kollab store, and starts a fresh pairing", async () => {
    (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
    const harness = storageHarness({
      online: true,
      computer: { name: "Studio Mac", lastSeen: Date.now() },
    });
    const { host, root } = await mountPhonePanel(harness.bridge.state);
    try {
      expect(host.textContent).toContain("Studio Mac");
      expect(host.textContent).toContain("Online");
      await clickButton("Unpair This Phone");
      expect(document.body.textContent).toContain(
        "Unpair from Studio Mac? This phone loses access and its saved data is erased.",
      );
      await clickButton("Erase Data and Unpair");
      await vi.waitFor(() => expect(harness.bridge.relink).toHaveBeenCalledOnce());

      expect(harness.bridge.unpair).toHaveBeenCalledOnce();
      expect(harness.bridge.closeTransport).toHaveBeenCalledOnce();
      expect(localStorage.getItem(IDENTITY)).toBeNull();
      expect(localStorage.getItem(PENDING)).toBeNull();
      expect(sessionStorage.length).toBe(0);
      expect(new Set(harness.deletedDatabases)).toEqual(new Set([
        "kollab-phonelink-keys",
        "kollab-phonelink-app",
        "kollab-chat-rows-v1",
        "kollab:webui:composer-attachments:v1",
        "kollab-future-store",
      ]));
      expect(harness.deletedCaches).toEqual(["kollab-phone-app"]);
      expect(harness.steps[0]).toBe("unpair");
      expect(harness.steps[1]).toBe("close");
      expect(harness.steps.at(-1)).toBe("relink");

      await expect(phoneIdentity()).rejects.toThrow("scan its QR code");
      const expires = Math.floor(Date.now() / 1000) + 180;
      window.location.hash = `#v=1&id=${"1".repeat(32)}&room=${"2".repeat(64)}&host=${"3".repeat(64)}&expires=${expires}`;
      const fresh = await phoneIdentity();
      expect(fresh.approved).toBe(false);
      expect(fresh.id).toBe("1".repeat(32));
      expect(sessionStorage.getItem(PENDING)).toContain(fresh.id);
    } finally {
      await act(async () => root.unmount());
      host.remove();
    }
  });

  it("shows the offline copy and erases locally without sending a revoke", async () => {
    (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
    const harness = storageHarness({
      online: false,
      computer: { name: "Studio Mac", lastSeen: Date.now() - 8 * 60_000 },
    });
    const { host, root } = await mountPhonePanel(harness.bridge.state);
    try {
      expect(host.textContent).toContain("Offline");
      await clickButton("Unpair This Phone");
      expect(document.body.textContent).toContain(
        "Your computer is offline. This phone's saved data is erased now, but the computer keeps this phone in its list until you remove it there (Settings > PhoneLink).",
      );
      await clickButton("Erase Saved Data");
      await vi.waitFor(() => expect(harness.bridge.relink).toHaveBeenCalledOnce());
      expect(harness.bridge.unpair).not.toHaveBeenCalled();
      expect(harness.bridge.closeTransport).toHaveBeenCalledOnce();
      expect(localStorage.getItem(IDENTITY)).toBeNull();
      expect(sessionStorage.length).toBe(0);
      expect(harness.steps[0]).toBe("close");
      expect(harness.steps.at(-1)).toBe("relink");
    } finally {
      await act(async () => root.unmount());
      host.remove();
    }
  });
});
