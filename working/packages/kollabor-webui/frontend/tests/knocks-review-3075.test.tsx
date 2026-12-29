// @vitest-environment jsdom
import { readFileSync } from "node:fs";
import path from "node:path";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { KnocksCardBody, SessionKnocks, type KnocksView } from "@/components/shell/SessionKnocks";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { KnocksCardData } from "@/knocks-card";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const ROUTE = "0011223344556677";
const KEY = "cd".repeat(32);
const data = (calling: boolean): KnocksCardData => ({
  address: "", domain: "kollabor.ai", mode: "everyone", online: true, ringing: [], missed: [], expected: [], blocked: [],
  calls: calling ? [{ route: ROUTE, target: `kollabor.ai/c/${ROUTE}`, state: "redialing", left: 48 }] : [],
  contacts: [{ key: KEY, device: "home-mac", route: ROUTE, agents: [{ name: "lapis", allowed: true, online: true }, { name: "ruby", allowed: false, online: true }] }],
});
let host: HTMLDivElement;
let root: Root;

beforeEach(() => {
  window.matchMedia = (() => ({ matches: false, media: "", onchange: null, addEventListener: () => {}, removeEventListener: () => {}, addListener: () => {}, removeListener: () => {}, dispatchEvent: () => false })) as typeof window.matchMedia;
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
});

const button = (name: string) => [...host.querySelectorAll("button")].find((item) => item.textContent?.trim() === name) as HTMLButtonElement | undefined;
const show = (view: KnocksView, calling: boolean, onAct = vi.fn(), message = "") => {
  act(() =>
    root.render(
      <TooltipProvider>
        <KnocksCardBody data={data(calling)} view={view} busy="" message={message} surface="panel" onView={() => {}} onAct={onAct} onClose={() => {}} onCopy={() => {}} copied={false} />
      </TooltipProvider>,
    ),
  );
  return onAct;
};
const contact: KnocksView = { name: "contact", key: KEY };

describe("what the vision review found on the Knocks card (#3075)", () => {
  it("keeps Block Knocks quieter than Knock Back, and says where to undo it", () => {
    show(contact, false);
    expect(button("Knock Back")!.parentElement).not.toBe(button("Block Knocks")!.parentElement);
    expect(button("Knock Back")!.dataset.variant).toBe("secondary");
    // Filled, so it reads as a button and not a heading; narrower than Knock Back, so it is not its equal.
    expect(button("Block Knocks")!.dataset.variant).toBe("outline");
    expect(button("Knock Back")!.className).toContain("w-full");
    expect(button("Block Knocks")!.className).not.toContain("w-full");
    expect(host.textContent).toContain("Unblock it under Blocked in Knocks.");
    expect(host.textContent).not.toContain("remove it there");
  });

  it("offers Stop in place of Knock Back while a call runs", () => {
    show(contact, true);
    expect(button("Stop Redialing")).toBeTruthy();
    expect(button("Knock Back")).toBeUndefined();
  });

  it("allows each agent with a switch, not a Remove button", () => {
    const onAct = show(contact, false);
    const [lapis, ruby] = [...host.querySelectorAll<HTMLButtonElement>('[role="switch"]')];
    expect(lapis.getAttribute("aria-checked")).toBe("true");
    expect(ruby.getAttribute("aria-label")).toBe("Let home-mac message ruby");
    expect(button("Remove")).toBeUndefined();
    act(() => ruby.click());
    expect(onAct).toHaveBeenCalledWith("allow", { id: `allow:${KEY}:ruby` });
    act(() => lapis.click());
    expect(onAct).toHaveBeenCalledWith("disallow", { id: `allow:${KEY}:lapis` });
  });

  it("shows a result above the buttons, where a phone can see it", () => {
    show(contact, false, vi.fn(), "Stopped knocking.");
    const status = host.querySelector('[role="status"]')!;
    expect(status.compareDocumentPosition(button("Knock Back")!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("keeps Knock and Expect off until an address is typed", () => {
    show({ name: "list" }, false);
    expect((host.querySelector('form button[type="submit"]') as HTMLButtonElement).disabled).toBe(true);
    show({ name: "expect" }, false);
    expect((host.querySelector('form button[type="submit"]') as HTMLButtonElement).disabled).toBe(true);
  });

  it("says Stopped knocking without the address, and forgets it once the card closes", async () => {
    const api = {
      getPanel: vi.fn(async () => ({ knocks: data(true) })),
      panelAction: vi.fn(async () => ({ ok: true, message: `Stopped knocking on kollabor.ai/c/${ROUTE}.`, panel: { knocks: data(false) } })),
    } as unknown as EngineApi;
    await act(async () => {
      root.render(
        <TooltipProvider>
          <SessionKnocks api={api} sessionId="s1" counts={{ ringing: 0, missed: 0 }} />
        </TooltipProvider>,
      );
    });
    const row = () => host.querySelector('button[aria-controls="session-knocks-card"]') as HTMLButtonElement;
    await act(async () => row().click());
    await act(async () => button("Stop Redialing")!.click());
    expect(host.querySelector('[role="status"]')!.textContent).toBe("Stopped knocking.");
    await act(async () => row().click());
    await act(async () => row().click());
    expect(host.querySelector("#session-knocks-card")).toBeTruthy();
    expect(host.querySelector('[role="status"]')).toBeNull();
  });

  it("draws Block Knocks as a plain button with an icon, since blocking can be undone", () => {
    show(contact, false);
    expect(button("Block Knocks")!.className).not.toMatch(/(^| )text-destructive/);
    expect(button("Block Knocks")!.querySelector("svg")).toBeTruthy();
  });

  it("gives its buttons a fill of their own on the phone sheet, whose card is the buttons' color", () => {
    act(() =>
      root.render(
        <TooltipProvider>
          <KnocksCardBody data={data(false)} view={contact} busy="" message="" surface="sheet" onView={() => {}} onAct={() => {}} onClose={() => {}} onCopy={() => {}} copied={false} />
        </TooltipProvider>,
      ),
    );
    expect(host.querySelector("#session-knocks-card")!.className).toContain("[&_[data-variant=secondary]]:bg-foreground/10");
  });

  it("asks before Delete, which cannot be undone, and lets you back out", () => {
    const onAct = vi.fn();
    const missed = { ...data(false), missed: [{ id: "m1", device: "bob-desk", text: "hi", at: 1_800_000_000 }, { id: "m2", device: "ana-desk", text: "yo", at: 1_800_000_001 }] };
    act(() =>
      root.render(
        <TooltipProvider>
          <KnocksCardBody data={missed} view={{ name: "list" }} busy="" message="" surface="panel" onView={() => {}} onAct={onAct} onClose={() => {}} onCopy={() => {}} copied={false} />
        </TooltipProvider>,
      ),
    );
    act(() => button("Delete")!.click());
    expect(onAct).not.toHaveBeenCalled();
    expect(host.textContent).toContain("Delete this knock? You cannot undo it.");
    act(() => button("Keep")!.click());
    expect(host.textContent).not.toContain("Delete this knock?");
    act(() => button("Delete")!.click());
    act(() => button("Delete Knock")!.click());
    expect(onAct).toHaveBeenCalledExactlyOnceWith("delete", { id: "missed:m1" });
  });

  it("says what to do when knocks cannot load", () => {
    act(() =>
      root.render(
        <TooltipProvider>
          <KnocksCardBody data={null} view={{ name: "list" }} busy="" message="" surface="panel" onView={() => {}} onAct={() => {}} onClose={() => {}} onCopy={() => {}} copied={false} />
        </TooltipProvider>,
      ),
    );
    expect(host.textContent).toContain("Knocks are unavailable right now. Trying again every few seconds.");
  });

  it("explains a sidebar contact with the shared hover card, not a browser tooltip", () => {
    const source = readFileSync(path.join(process.cwd(), "src/components/shell/AppSidebar.tsx"), "utf8");
    expect(source).not.toContain('title="Open Knocks');
    expect(source).toContain("card={KNOCK_CARDS.contact}");
  });

  it("shows a sidebar contact's whole action, with no trust word in front of it", () => {
    const source = readFileSync(path.join(process.cwd(), "src/components/shell/AppSidebar.tsx"), "utf8");
    expect(source).toContain("Choose Agents");
    expect(source).not.toContain("titleCase(contact.trust)");
  });
});
