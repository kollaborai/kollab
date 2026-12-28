// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { AgentNetwork, EngineApi } from "@/api";
import { PickerList } from "@/components/panels/PickerList";
import networksTopic from "@/learn/topics/networks.json";
import { KNOCK_CARDS, KnocksCardBody, SessionKnocks, type KnocksView } from "@/components/shell/SessionKnocks";
import { TooltipProvider } from "@/components/ui/tooltip";
import { knockNotice } from "@/knock-notice";
import { type KnocksCardData, knockCounts, recentOutcome } from "@/knocks-card";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

type Contact = KnocksCardData["contacts"][number];
const KEY = "cd".repeat(32);

const contact = (over: Partial<Contact> = {}): Contact => ({
  key: KEY,
  device: "home-mac",
  route: "0011223344556677",
  agents: [
    { name: "lapis", allowed: true, online: true },
    { name: "ruby", allowed: false, online: true },
  ],
  ...over,
});
const card = (...contacts: Contact[]): KnocksCardData => ({
  address: "", domain: "kollabor.ai", mode: "everyone", online: true,
  ringing: [], calls: [], missed: [], expected: [], blocked: [], contacts,
});
const held = (id: string, left: number, text = "Can we move Friday to 3 PM?") => ({
  id, agent: "lapis", text, at: 1_800_000_000, left,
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

const show = (view: KnocksView, data: KnocksCardData, onAct = vi.fn()) => {
  act(() =>
    root.render(
      <TooltipProvider>
        <KnocksCardBody data={data} view={view} busy="" message="" surface="panel" onView={() => {}} onAct={onAct} onClose={() => {}} onCopy={() => {}} copied={false} />
      </TooltipProvider>,
    ),
  );
  return onAct;
};
const button = (name: string) => [...host.querySelectorAll("button")].find((item) => item.textContent?.trim() === name) as HTMLButtonElement | undefined;
const radios = () => [...host.querySelectorAll<HTMLInputElement>('input[type="radio"]')];
const contactView: KnocksView = { name: "contact", key: KEY };
const allowSwitch = '[aria-label="Let home-mac message lapis"]';

describe("who sees a contact's messages first (#3071)", () => {
  it("offers the three choices under one label, each with its one line", () => {
    show(contactView, card(contact({ trust: "agents" })));
    expect(host.textContent).toContain("Who Sees Their Messages First");
    const group = [...host.querySelectorAll('[role="radiogroup"] label')].map((item) => item.textContent);
    expect(group).toEqual([
      "Always AllowStraight to any of your agents. Nobody is asked.",
      "Allow Some AgentsOnly the agents you allow below.",
      "Ask MeNew messages wait for you first.",
    ]);
    expect(radios().map((item) => item.value)).toEqual(["open", "agents", "ask"]);
  });

  it("checks the saved choice, and Allow Some Agents when none is saved", () => {
    show(contactView, card(contact({ trust: "ask" })));
    expect(radios().find((item) => item.checked)?.value).toBe("ask");
    show(contactView, card(contact()));
    expect(radios().find((item) => item.checked)?.value).toBe("agents");
  });

  it("sends the chosen level for this contact", () => {
    const onAct = show(contactView, card(contact({ trust: "agents" })));
    act(() => radios().find((item) => item.value === "open")!.click());
    expect(onAct).toHaveBeenCalledWith("trust", { key: KEY, level: "open" });
  });

  it("hides the per-agent list under Always Allow, where it has no effect", () => {
    show(contactView, card(contact({ trust: "open" })));
    expect(host.querySelector(allowSwitch)).toBeNull();
    expect(host.textContent).not.toContain("May Message");
    show(contactView, card(contact({ trust: "ask" })));
    expect(host.querySelector(allowSwitch)).not.toBeNull();
  });

  it("shows held messages with the time left, and Accept or Decline sends its id", () => {
    const onAct = show(contactView, card(contact({ trust: "ask", held: [held("t1", 290)], waiting: 1 })));
    const t = host.textContent ?? "";
    expect(t).toContain("Can we move Friday to 3 PM?");
    expect(t).toContain("4:50 left");
    expect(t.indexOf("Can we move Friday")).toBeLessThan(t.indexOf("Who Sees Their Messages First"));
    act(() => button("Accept")!.click());
    expect(onAct).toHaveBeenCalledWith("accept_message", { id: "t1" });
    act(() => button("Decline")!.click());
    expect(onAct).toHaveBeenCalledWith("decline_message", { id: "t1" });
  });

  it("says how many more wait under the rows it shows, and nothing when none are left out", () => {
    show(contactView, card(contact({ trust: "ask", held: [held("t1", 290)], waiting: 3 })));
    expect(host.textContent).toContain("2 more waiting");
    show(contactView, card(contact({ trust: "ask", held: [held("t1", 290)], waiting: 1 })));
    expect(host.textContent).not.toContain("more waiting");
  });

  it("puts the held messages of every contact at the top of the card's list", () => {
    show({ name: "list" }, card(
      contact({ trust: "ask", held: [held("t1", 200, "Friday?")], waiting: 1 }),
      contact({ key: "ee".repeat(32), device: "work-desk", route: "8899aabbccddeeff", trust: "agents", agents: [] }),
    ));
    const t = host.textContent ?? "";
    expect(t).toContain("Friday?");
    expect(t).toContain("3:20 left");
    expect(t.indexOf("Friday?")).toBeLessThan(t.indexOf("Knock List"));
  });

  it("says what each Knock List row allows, by its choice", () => {
    show({ name: "list" }, card(
      contact({ key: "aa".repeat(32), device: "open-desk", trust: "open" }),
      contact({ key: "bb".repeat(32), device: "ask-desk", trust: "ask" }),
      contact({ key: "cc".repeat(32), device: "some-desk", trust: "agents" }),
    ));
    const t = host.textContent ?? "";
    expect(t).toContain("Always allowed");
    expect(t).toContain("Asks you first");
    expect(t).toContain("May message 1 agent");
  });

  it("never tells the person to type a command", () => {
    const busy = card(contact({ trust: "ask", held: [held("t1", 290)], waiting: 2 }));
    show(contactView, busy);
    expect(host.textContent).not.toContain("/connect");
    show({ name: "list" }, busy);
    expect(host.textContent).not.toContain("/connect");
  });
});

describe("the owner hears about a message that waits (#3071)", () => {
  const network = (knocks: Record<string, unknown>) =>
    ({ device: "mac", remote: [], networks: [{ id: "a", name: "a", devices: [], folder: "/work", knocks }] }) as unknown as AgentNetwork;

  it("counts the waiting messages for the folder's Knocks row", () => {
    expect(knockCounts(network({ ringing: [], missed: 0, notices: [], asks: ["home-mac"], waiting: 2 }), "/work")).toEqual({ ringing: 0, missed: 0, waiting: 2 });
  });

  it("names the device that sent one message, and offers View", () => {
    expect(knockNotice(network({ ringing: [], missed: 0, notices: [], asks: ["home-mac"], waiting: 1 }))).toMatchObject({
      text: "home-mac sent a message that waits for you.",
      action: "View",
      folder: "/work",
    });
  });

  it("counts several messages, and ringing still comes first", () => {
    expect(knockNotice(network({ ringing: [], missed: 0, notices: [], asks: ["home-mac", "work-desk"], waiting: 2 }))?.text).toBe("2 messages wait for you.");
    expect(knockNotice(network({ ringing: ["friend-desk"], missed: 0, notices: [], asks: ["home-mac"], waiting: 1 }))?.text).toBe("friend-desk is knocking.");
  });

  it("comes before the latest call outcome", () => {
    const outcome = [{ at: 5, text: "Returned your knock." }];
    expect(knockNotice(network({ ringing: [], missed: 0, notices: outcome, asks: ["home-mac"], waiting: 1 }))?.text).toBe("home-mac sent a message that waits for you.");
  });

  it("shows N waiting on the session panel's Knocks row when nothing rings", () => {
    act(() =>
      root.render(
        <TooltipProvider>
          <SessionKnocks api={{} as EngineApi} sessionId="s1" counts={{ ringing: 0, missed: 0, waiting: 2 }} />
        </TooltipProvider>,
      ),
    );
    expect(host.textContent).toContain("2 waiting");
  });
});

describe("what the first source review found (#3071, #3073, #3074)", () => {
  const long = "a".repeat(280);
  const whole = `${long} and wire the money`;

  it("reads a cut held message in full before the owner answers it", async () => {
    vi.useFakeTimers();
    const api = {
      getPanel: vi.fn(async () => ({ knocks: card(contact({ trust: "ask", held: [held("m1", 540, long)], waiting: 1 })) })),
      panelAction: vi.fn(async () => ({ ok: true, message: whole })),
    };
    await act(async () => {
      root.render(
        <TooltipProvider>
          <SessionKnocks api={api as unknown as EngineApi} sessionId="s1" counts={{ ringing: 0, missed: 0, waiting: 1 }} />
        </TooltipProvider>,
      );
    });
    await act(async () => host.querySelector<HTMLButtonElement>("button")!.click());
    await act(async () => vi.advanceTimersByTimeAsync(4500));
    expect(host.textContent).toContain("and wire the money");
    expect(api.panelAction.mock.calls.filter((call: unknown[]) => call[2] === "message")).toEqual([["s1", "connect-knocks", "message", { id: "m1" }]]);
    vi.useRealTimers();
  });

  it("says when the network setting overrides Always Allow, and shows the agents that count then", () => {
    show(contactView, { ...card(contact({ trust: "open" })), network_manual: true });
    expect(host.textContent).toContain("Network trust is set to manual, which overrides Always Allow");
    expect(host.querySelector(allowSwitch)).not.toBeNull();
    show({ name: "list" }, { ...card(contact({ trust: "open" })), network_manual: true });
    expect(host.textContent).toContain("May message 1 agent");
    expect(host.textContent).not.toContain("Always allowed");
  });

  it("offers Let In Once only when it can name the agent", () => {
    const ringing = [{ id: "k1", device: "ana-laptop", text: "Ana from Acme", left: 200 }];
    const ring = { name: "ring", id: "k1", step: 1 } as KnocksView;
    show(ring, { ...card(), ringing });
    expect(button("Let In Once")).toBeUndefined();
    show(ring, { ...card(), ringing, agent: "lapis" });
    expect(button("Let In Once")).toBeDefined();
  });

  it("says a held message waits for the owner, not for the agent", () => {
    expect(recentOutcome({ id: "m1", key: "cd".repeat(32), device: "home-mac", agent: "lapis", text: "", at: 1, outcome: "held" })).toBe("Waiting for you");
  });
});

describe("what the second source review found (#3071, #3073)", () => {
  const long = "a".repeat(280);
  const asking = () => card(contact({ trust: "ask", held: [held("m1", 540, long)], waiting: 1 }));
  const flush = () => act(async () => vi.advanceTimersByTimeAsync(0));
  const open = async (api: { getPanel: unknown; panelAction: unknown }) => {
    vi.useFakeTimers();
    await act(async () => {
      root.render(
        <TooltipProvider>
          <SessionKnocks api={api as unknown as EngineApi} sessionId="s1" counts={{ ringing: 0, missed: 0, waiting: 1 }} />
        </TooltipProvider>,
      );
    });
    await act(async () => host.querySelector<HTMLButtonElement>("button")!.click());
    await flush();
  };
  afterEach(() => vi.useRealTimers());

  it("holds Accept back until the whole message is on screen, and reads again after a failure", async () => {
    let answer: (value: unknown) => void = () => {};
    const panelAction = vi
      .fn()
      .mockImplementationOnce(async () => Promise.reject(new Error("offline")))
      .mockImplementationOnce(() => new Promise((resolve) => (answer = resolve)));
    await open({ getPanel: vi.fn(async () => ({ knocks: asking() })), panelAction });
    expect(button("Accept")!.disabled).toBe(true);
    expect(button("Decline")!.disabled).toBe(false);
    await act(async () => vi.advanceTimersByTimeAsync(2100)); // the next refresh asks again
    expect(panelAction).toHaveBeenCalledTimes(2);
    expect(button("Accept")!.disabled).toBe(true);
    await act(async () => answer({ ok: true, message: `${long} and wire the money` }));
    await flush();
    expect(host.textContent).toContain("and wire the money");
    expect(button("Accept")!.disabled).toBe(false);
  });

  it("keeps a saved choice when an older refresh lands after it", async () => {
    let poll: (value: unknown) => void = () => {};
    let saved: (value: unknown) => void = () => {};
    const getPanel = vi
      .fn()
      .mockImplementationOnce(async () => ({ knocks: card(contact({ trust: "agents" })) }))
      .mockImplementation(() => new Promise((resolve) => (poll = resolve)));
    const panelAction = vi.fn(() => new Promise((resolve) => (saved = resolve)));
    await open({ getPanel, panelAction });
    await act(async () => [...host.querySelectorAll("button")].find((item) => item.textContent?.startsWith("home-mac"))!.click());
    await act(async () => radios().find((item) => item.value === "open")!.click());
    await act(async () => vi.advanceTimersByTimeAsync(2100)); // a refresh starts while the choice is still saving
    await act(async () => saved({ ok: true, message: "", panel: { knocks: card(contact({ trust: "open" })) } }));
    await act(async () => poll({ knocks: card(contact({ trust: "agents" })) }));
    await flush();
    expect(radios().find((item) => item.checked)?.value).toBe("open");
  });

  it("opens a contact that was accepted before on what it may already do", async () => {
    const ringing = [{ id: "k1", device: "home-mac", text: "Me again", left: 200 }];
    const after = card(contact({ trust: "open" }));
    const api = {
      getPanel: vi.fn(async () => ({ knocks: { ...after, ringing } })),
      panelAction: vi.fn(async () => ({ ok: true, message: "", panel: { knocks: after } })),
    };
    await open(api);
    await act(async () => [...host.querySelectorAll("button")].find((item) => item.textContent?.endsWith("View"))!.click());
    await act(async () => button("Accept")!.click());
    await flush();
    expect(host.textContent).not.toContain("Nothing is allowed until you choose");
    expect(radios().find((item) => item.checked)?.value).toBe("open");
  });

  it("lets a keyboard open a cut message", async () => {
    const tall = vi.spyOn(HTMLElement.prototype, "scrollHeight", "get").mockReturnValue(99);
    const onRead = vi.fn();
    const data = { ...card(contact()), recent: [{ id: "m1", key: "cd".repeat(32), device: "home-mac", agent: "lapis", text: long, at: 1_800_000_000, outcome: "delivered" }] };
    act(() =>
      root.render(
        <TooltipProvider>
          <KnocksCardBody data={data} view={{ name: "list" }} busy="" message="" surface="panel" onView={() => {}} onAct={() => {}} onClose={() => {}} onCopy={() => {}} copied={false} onRead={onRead} />
        </TooltipProvider>,
      ),
    );
    const text = host.querySelector<HTMLElement>("li [data-full-text]")!;
    expect(text.tabIndex).toBe(0);
    act(() => text.focus());
    expect(onRead).toHaveBeenCalledWith("m1");
    tall.mockRestore();
  });
});

describe("Settings > Network > Knocks (#3071)", () => {
  it("wraps a waiting message, so nobody accepts words the row cut off", () => {
    const detail = `for lapis · 9:10 left · "${"Can you run the smoke test on Friday? ".repeat(4)}"`;
    const panel = {
      panel: "connect-knocks", kind: "picker", title: "Knocks",
      rows: [{ id: "held:t1", label: "home-mac", detail, group: "Waiting For You", current: false, badges: [], actions: ["accept_message"] }],
      row_actions: [{ id: "accept_message", label: "Accept" }],
    } as unknown as Parameters<typeof PickerList>[0]["panel"];
    act(() =>
      root.render(
        <TooltipProvider>
          <PickerList panel={panel} busy={false} onRowAction={() => {}} onToolbarAction={() => {}} onControlChange={() => {}} draft={{}} onDraftChange={() => {}} />
        </TooltipProvider>,
      ),
    );
    const line = [...host.querySelectorAll("span")].find((item) => item.textContent === detail)!;
    expect(line.className).toContain("break-words");
    expect(line.className).not.toContain("whitespace-nowrap");
  });
});

describe("what the screens say about a contact (#3071)", () => {
  it("never says that accepting a knock joins a network", () => {
    expect(KNOCK_CARDS.accept.description).not.toMatch(/onto your network/i);
    expect(KNOCK_CARDS.accept.description).toMatch(/does not join your network/i);
  });

  it("teaches the trust choices and Let In Once in Learn, with no terminal step", () => {
    const steps = networksTopic.workflows.find((item) => item.id === "answer-a-knock")!.steps.map((step) => step.action).join(" ");
    for (const label of ["Always Allow", "Allow Some Agents", "Ask Me", "Let In Once"]) expect(steps).toContain(label);
    expect(steps).not.toMatch(/\/connect|terminal/i);
  });
});
