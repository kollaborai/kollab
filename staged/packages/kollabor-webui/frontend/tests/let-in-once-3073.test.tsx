// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { KnocksCardBody, SessionKnocks, type KnocksView } from "@/components/shell/SessionKnocks";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { KnocksCardData } from "@/knocks-card";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const ROUTE = "0011223344556677";
const HELP = "friend-desk can hold one conversation with lapis. It is not added to your Knock List, and it is gone when the conversation ends or after an hour.";
const RING: KnocksView = { name: "ring", id: "r1", step: 1 };
const LIST: KnocksView = { name: "list" };

const data = (over: Partial<KnocksCardData> = {}): KnocksCardData => ({
  address: "",
  domain: "kollabor.ai",
  mode: "everyone",
  online: true,
  agent: "lapis",
  ringing: [{ id: "r1", device: "friend-desk", text: "Can we talk Friday?", left: 271 }],
  calls: [],
  missed: [],
  expected: [],
  blocked: [],
  contacts: [],
  ...over,
});

let host: HTMLDivElement;
let root: Root;

beforeEach(() => {
  window.matchMedia = (() => ({ matches: false, media: "", onchange: null, addEventListener: () => {}, removeEventListener: () => {}, addListener: () => {}, removeListener: () => {}, dispatchEvent: () => false })) as typeof window.matchMedia;
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const button = (name: string) => [...host.querySelectorAll("button")].find((item) => item.textContent?.trim() === name) as HTMLButtonElement | undefined;
const rowWith = (text: string) => [...host.querySelectorAll("button")].find((item) => item.textContent?.includes(text)) as HTMLButtonElement | undefined;
const show = (view: KnocksView, card: KnocksCardData, onAct = vi.fn()) => {
  act(() =>
    root.render(
      <TooltipProvider>
        <KnocksCardBody data={card} view={view} busy="" message="" surface="panel" onView={() => {}} onAct={onAct} onClose={() => {}} onCopy={() => {}} copied={false} />
      </TooltipProvider>,
    ),
  );
  return onAct;
};
const apiReturning = (ok: boolean, message: string, knocks: KnocksCardData) =>
  ({
    getPanel: vi.fn(async () => ({ knocks: data() })),
    panelAction: vi.fn(async () => ({ ok, message, panel: { knocks } })),
  }) as unknown as EngineApi;
/** The card opened from its row, then the ringing knock's step 1, the way a person reaches it. */
const openRing = async (api: EngineApi) => {
  await act(async () => {
    root.render(
      <TooltipProvider>
        <SessionKnocks api={api} sessionId="s1" counts={{ ringing: 1, missed: 0 }} />
      </TooltipProvider>,
    );
  });
  await act(async () => (host.querySelector('button[aria-controls="session-knocks-card"]') as HTMLButtonElement).click());
  await act(async () => rowWith("friend-desk")!.click());
};

describe("Let In Once on the ringing walkthrough (#3073)", () => {
  it("puts Let In Once beside Accept, ahead of Decline", () => {
    show(RING, data());
    expect(button("Let In Once")).toBeTruthy();
    expect(button("Let In Once")!.parentElement).toBe(button("Accept")!.parentElement);
    expect(button("Accept")!.compareDocumentPosition(button("Let In Once")!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(button("Let In Once")!.compareDocumentPosition(button("Decline")!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("gives Let In Once a 44 px touch target like its neighbours", () => {
    show(RING, data());
    expect(button("Let In Once")!.className).toContain("pointer-coarse:min-h-11");
  });

  it("sends accept_once with the knock's id and its card's agent", () => {
    const onAct = show(RING, data());
    act(() => button("Let In Once")!.click());
    expect(onAct).toHaveBeenCalledExactlyOnceWith("accept_once", { id: "ringing:r1", agent: "lapis" });
  });

  it("names the agent in the lines under the buttons, at every width and with any pointer", () => {
    show(RING, data());
    const line = [...host.querySelectorAll("p")].find((item) => item.textContent?.includes("Let In Once lets it hold one conversation with lapis, up to one hour, without adding it."));
    expect(line).toBeTruthy();
    expect(line!.closest('[class*="hidden"]')).toBeNull();
    expect(button("Block")!.compareDocumentPosition(line!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("opens the same help as a hover card when a mouse rests on the button", async () => {
    show(RING, data());
    const count = () => document.body.textContent!.split(HELP).length - 1;
    const before = count();
    vi.useFakeTimers();
    await act(async () => {
      const hover = new MouseEvent("pointerover", { bubbles: true });
      Object.defineProperty(hover, "pointerType", { value: "mouse" });
      button("Let In Once")!.dispatchEvent(hover);
      await vi.advanceTimersByTimeAsync(250);
    });
    expect(button("Let In Once")!.getAttribute("data-state")).toBe("open");
    expect(count()).toBe(before + 1);
  });

  it("skips step 2 and returns to the list once the hub lets the knock in", async () => {
    const guests = [{ route: ROUTE, device: "friend-desk", agent: "lapis", left: 3600 }];
    const api = apiReturning(true, "Friend-desk can message lapis for one hour.", data({ ringing: [], guests }));
    await openRing(api);
    await act(async () => button("Let In Once")!.click());
    expect(api.panelAction).toHaveBeenCalledWith("s1", "connect-knocks", "accept_once", { id: "ringing:r1", agent: "lapis" });
    expect(host.textContent).not.toContain("Step 2 of 2");
    expect(host.textContent).toContain("Knock List");
    expect(host.querySelector('[role="status"]')!.textContent).toBe("Friend-desk can message lapis for one hour.");
  });

  it("keeps the knock ringing and shows the panel's line when the hub refuses", async () => {
    const api = apiReturning(false, "Let In Once is not available here.", data());
    await openRing(api);
    await act(async () => button("Let In Once")!.click());
    expect(host.querySelector('[role="alert"]')!.textContent).toBe("Let In Once is not available here.");
    expect(host.textContent).toContain("friend-desk is knocking");
    expect(host.textContent).toContain("Step 1 of 2");
    expect(button("Let In Once")).toBeTruthy();
  });
});

describe("the In For This Conversation section (#3073)", () => {
  const guest = { route: ROUTE, device: "phone", agent: "lapis", left: 3120 };

  it("lists each guest with minutes left, and End Now ends it", () => {
    const onAct = show(LIST, data({ ringing: [], guests: [guest] }));
    expect(host.textContent).toContain("In For This Conversation");
    expect(host.textContent).toContain("phonelapis · 52 min left");
    expect(button("End Now")!.className).toContain("pointer-coarse:min-h-11");
    act(() => button("End Now")!.click());
    expect(onAct).toHaveBeenCalledExactlyOnceWith("end_guest", { id: `guest:${ROUTE}` });
  });

  it("counts a guest with under a minute left as one minute left", () => {
    show(LIST, data({ ringing: [], guests: [{ ...guest, left: 45 }] }));
    expect(host.textContent).toContain("phonelapis · 1 min left");
  });

  it("shows no section when no guest is in", () => {
    show(LIST, data({ ringing: [], guests: [] }));
    expect(host.textContent).not.toContain("In For This Conversation");
    show(LIST, data({ ringing: [] }));
    expect(host.textContent).not.toContain("In For This Conversation");
    expect(button("End Now")).toBeUndefined();
  });
});
