// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, type EngineApi } from "@/api";
import { PhoneLinkPanel } from "@/components/panels/PhoneLinkPanel";
import { TooltipProvider } from "@/components/ui/tooltip";
import { storeUpdateUrl } from "@/phonelink/version-gate";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const APP_STORE = "https://apps.apple.com/app/id6846615203";

describe("the phone app's page in the App Store (#3391, #3392)", () => {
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
    window.history.replaceState(null, "", "/");
  });

  async function open(path: string) {
    window.history.replaceState(null, "", path);
    const api = {
      phoneLinkState: vi.fn(async () => { throw new ApiError("Kollab Engine is not reachable.", 502, undefined); }),
    } as unknown as EngineApi;
    await act(async () => {
      root.render(
        <TooltipProvider>
          <PhoneLinkPanel api={api} onOpenNetwork={() => {}} />
        </TooltipProvider>,
      );
    });
    await act(async () => {});
    return [...host.querySelectorAll("a")].filter((link) => /apple|google/.test(link.href));
  }

  it("is offered on the computer, beside the way through the browser", async () => {
    const links = await open("/");
    expect(links.map((link) => link.href)).toEqual([APP_STORE]);
    expect(links[0].target).toBe("_blank");
    expect(host.textContent).toContain("Kollab opens in Safari or Chrome");
    expect(host.textContent).toContain("Pair a Computer");
    expect(host.textContent).not.toContain("No extra app");
  });

  it("is not offered to a person who already has the app", async () => {
    expect(await open("/relay/v1/phone/")).toEqual([]);
    expect(host.textContent).toContain("Create a QR Code");
    expect(host.textContent).not.toContain("App Store");
  });

  it("is where Update Kollab goes on an iPhone", () => {
    expect(storeUpdateUrl("ios")).toBe(APP_STORE);
  });
});
