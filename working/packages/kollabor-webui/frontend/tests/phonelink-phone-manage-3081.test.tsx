// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { EngineApi, PhoneLinkState } from "@/api";
import { PhoneLinkPanel } from "@/components/panels/PhoneLinkPanel";
import { TooltipProvider } from "@/components/ui/tooltip";
import { setPhoneAppLinkBridge } from "@/phonelink/loader/app-shell";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const NOW = 1_800_000_000;

function phoneLinkState(): PhoneLinkState {
  return {
    state: "ready",
    message: "",
    network: "home",
    device: "mac",
    phones: [
      { id: "linked1", name: "My Phone", linked: true, connected: true, expires_at: NOW + 300, last_seen: null, fingerprint: "AB12", pending: [] },
      { id: "waiting1", name: "New Phone", linked: false, connected: false, expires_at: NOW + 300, last_seen: null, fingerprint: "CD34", pending: [{ key: "peer-key", code: "123-456" }] },
    ],
  };
}

describe("PhoneLink panel on a paired phone (#3081)", () => {
  let host: HTMLDivElement;
  let root: ReturnType<typeof createRoot>;

  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(NOW * 1000);
    window.history.pushState({}, "", "/relay/v1/phone/app");
    host = document.createElement("div");
    document.body.append(host);
    root = createRoot(host);
  });

  afterEach(() => {
    act(() => root.unmount());
    host.remove();
    delete (globalThis as { __KOLLAB_APP__?: unknown }).__KOLLAB_APP__;
    window.history.pushState({}, "", "/");
    vi.restoreAllMocks();
    vi.useRealTimers();
  });

  async function open() {
    const api = {
      phoneLinkState: vi.fn(async () => phoneLinkState()),
      linkPhone: vi.fn(),
      approvePhoneLink: vi.fn(async () => phoneLinkState()),
      revokePhoneLink: vi.fn(async () => phoneLinkState()),
    } as unknown as EngineApi;
    await act(async () => {
      root.render(
        <TooltipProvider>
          <PhoneLinkPanel api={api} onOpenNetwork={() => {}} />
        </TooltipProvider>,
      );
    });
    await act(async () => {});
    return api;
  }

  const button = (name: string) =>
    Array.from(host.querySelectorAll("button")).find(
      (item) => item.textContent?.trim() === name || item.getAttribute("aria-label") === name,
    ) as HTMLButtonElement | undefined;

  it("shows the full PhoneLink manager instead of the computer-only note", async () => {
    await open();

    expect(host.textContent).toContain("Create a QR Code");
    expect(button("Link a Phone")).toBeDefined();
    expect(host.textContent).toContain("Your Phones");
    expect(host.textContent).not.toContain("Manage PhoneLink on Your Computer");
  });

  it("approves a waiting phone from the phone", async () => {
    const api = await open();

    await act(async () => button("Approve Phone")!.click());

    expect(api.approvePhoneLink).toHaveBeenCalledWith("waiting1", "peer-key", true);
  });

  it("says Creating Code only while a code is being created, not while approving", async () => {
    const api = await open();
    let finish: () => void = () => {};
    (api.approvePhoneLink as ReturnType<typeof vi.fn>).mockImplementation(
      () => new Promise((resolve) => { finish = () => resolve(phoneLinkState()); }),
    );

    await act(async () => button("Approve Phone")!.click());

    expect(host.textContent).not.toContain("Creating Code");
    expect(button("Link a Phone")?.disabled).toBe(true);
    await act(async () => finish());
  });

  it("revokes a linked phone from the phone after the confirmation", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const api = await open();

    await act(async () => button("Revoke Access for My Phone")!.click());

    expect(api.revokePhoneLink).toHaveBeenCalledWith("linked1", true);
  });

  it("keeps the store app's Paired Computer section above the manager", async () => {
    setPhoneAppLinkBridge({
      getState: () => ({ online: true, computer: { name: "Studio Mac", lastSeen: null } }),
      unpair: async () => {},
      closeTransport: () => {},
    });
    await open();

    const text = host.textContent ?? "";
    expect(text).toContain("Paired Computer");
    expect(text).toContain("Studio Mac");
    expect(button("Unpair This Phone")).toBeDefined();
    expect(text.indexOf("Paired Computer")).toBeLessThan(text.indexOf("Create a QR Code"));
  });
});
