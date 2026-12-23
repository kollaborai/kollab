// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, type EngineApi } from "@/api";
import { PhoneLinkPanel } from "@/components/panels/PhoneLinkPanel";
import { TooltipProvider } from "@/components/ui/tooltip";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const REFUSED = "Phones can only be managed on the computer running Kollab.";

describe("PhoneLink settings on a device that is not the computer (#1901)", () => {
  let host: HTMLDivElement;
  let root: ReturnType<typeof createRoot>;

  beforeEach(() => {
    vi.useFakeTimers();
    host = document.createElement("div");
    document.body.append(host);
    root = createRoot(host);
  });

  afterEach(() => {
    act(() => root.unmount());
    host.remove();
    vi.useRealTimers();
  });

  async function open(phoneLinkState: () => Promise<unknown>) {
    const api = { phoneLinkState: vi.fn(phoneLinkState) } as unknown as EngineApi;
    await act(async () => {
      root.render(
        <TooltipProvider>
          <PhoneLinkPanel api={api} onOpenNetwork={() => {}} />
        </TooltipProvider>,
      );
    });
    await act(async () => {});
    return api.phoneLinkState as ReturnType<typeof vi.fn>;
  }

  it("says where phones are managed, with no setup steps, button or retry", async () => {
    const calls = await open(async () => {
      throw new ApiError(REFUSED, 403, { detail: REFUSED });
    });

    expect(host.textContent).toContain("Manage PhoneLink on Your Computer");
    expect(host.textContent).toContain("Open PhoneLink in Kollab on your computer");
    expect(host.textContent).not.toContain("Create a QR Code");
    expect(host.textContent).not.toContain("Checking your connection");
    expect(host.querySelector("button")).toBeNull();
    expect(host.querySelector('[role="alert"]')).toBeNull();

    const before = calls.mock.calls.length;
    await act(async () => {
      vi.advanceTimersByTime(10_000);
    });
    expect(calls.mock.calls.length).toBe(before); // it stops asking: the answer cannot change from this device
  });

  it("keeps the setup steps and the retry for any other failure", async () => {
    await open(async () => {
      throw new ApiError("Kollab Engine is not reachable.", 502, undefined);
    });

    expect(host.textContent).toContain("Create a QR Code");
    expect(host.textContent).toContain("Kollab Engine is not reachable.");
    expect(host.textContent).toContain("Try Again");
  });

  it("shows the setup steps on the computer itself", async () => {
    await open(async () => ({ state: "ready", message: "", phones: [] }));

    expect(host.textContent).toContain("Create a QR Code");
    expect(host.textContent).not.toContain("Manage PhoneLink on Your Computer");
  });
});
