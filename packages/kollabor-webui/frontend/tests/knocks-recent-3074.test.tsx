// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { EngineApi } from "../src/api";
import { KnocksCardBody, type KnocksView, SessionKnocks } from "../src/components/shell/SessionKnocks";
import { TooltipProvider } from "../src/components/ui/tooltip";
import type { KnocksCardData } from "../src/knocks-card";

vi.mock("@/hooks/use-mobile", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-mobile")>()),
  useIsMobile: () => false,
}));

// The hub keeps 280 characters of a message for its Recent row; a row at that length was cut (#3074).
const cut = (word: string) => `${word} `.repeat(100).slice(0, 280);
const CUT = cut("alpha");
const FULL = `${CUT}and the end.`;
const KEY = "cd".repeat(32);
const AT = Math.floor(new Date(2026, 11, 20, 19, 34).getTime() / 1000);
const WHEN = new Date(AT * 1000).toLocaleString(undefined, {
  month: "short",
  day: "numeric",
  hour: "numeric",
  minute: "2-digit",
});
const plain = (value: string) => value.replace(/\s+/g, " ");

const row = (id: string, outcome: string, device = "home-mac", agent = "lapis", body = "Are you free Friday?", key = device === "home-mac" ? KEY : "ef".repeat(32)) => ({
  id,
  key,
  device,
  agent,
  text: body,
  at: AT,
  outcome,
});
const RECENT = [
  row("t1", "delivered", "home-mac", "lapis", CUT),
  row("t2", "refused", "home-mac", "ruby"),
  row("t3", "waiting", "bob-desk", "lapis", cut("bravo")),
];

const DATA: KnocksCardData = {
  address: "kollabor.ai/c/2de7f5747c678184",
  domain: "kollabor.ai",
  mode: "everyone",
  online: true,
  ringing: [],
  calls: [],
  missed: [{ id: "m1", device: "bob-desk", text: "hello", at: AT }],
  expected: [],
  blocked: [{ route: "fedcba9876543210", device: "old-desk" }],
  contacts: [
    {
      key: KEY,
      device: "home-mac",
      route: "0011223344556677",
      agents: [{ name: "lapis", allowed: true, online: true }],
    },
  ],
};
const withRecent = (recent: KnocksCardData["recent"], extra: Partial<KnocksCardData> = {}): KnocksCardData => ({
  ...DATA,
  recent,
  ...extra,
});

const render = (view: KnocksView, data: KnocksCardData) =>
  renderToStaticMarkup(
    <TooltipProvider>
      <KnocksCardBody data={data} view={view} busy="" message="" surface="panel" onView={() => {}} onAct={() => {}} onClose={() => {}} onCopy={() => {}} copied={false} />
    </TooltipProvider>,
  );
const text = (html: string) => html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");

describe("the Recent list on the Knocks card (#3074)", () => {
  it("is the card's last section, after the Knock List, Missed and Blocked", () => {
    const t = text(render({ name: "list" }, withRecent(RECENT)));
    expect(t).toContain("Recent");
    expect(t.indexOf("Recent")).toBeGreaterThan(t.indexOf("Blocked"));
  });

  it("shows each row's device and time, its text, and what became of it", () => {
    const t = text(render({ name: "list" }, withRecent(RECENT)));
    expect(t).toContain(plain(`home-mac · ${WHEN}`));
    expect(t).toContain("Are you free Friday?");
    expect(t).toContain("Delivered to lapis");
    expect(t).toContain("Refused: not allowed to message ruby");
    expect(t).toContain("Waiting for lapis");
  });

  it.each([
    ["delivered", "Delivered to lapis"],
    ["refused", "Refused: not allowed to message lapis"],
    ["waiting", "Waiting for lapis"],
    ["ended", "Ended before an answer"],
    ["declined", "Declined"],
    ["unknown:bogus", "Unknown outcome (bogus)"],
  ])("names the outcome %s as %s", (outcome, line) => {
    expect(text(render({ name: "list" }, withRecent([row("x", outcome)])))).toContain(line);
  });

  it("says so when no contact has written yet", () => {
    expect(text(render({ name: "list" }, withRecent([])))).toContain("No messages from contacts yet.");
  });

  it("says the list could not be read while the rest of the card still shows", () => {
    const t = text(render({ name: "list" }, withRecent([], { recent_error: true })));
    expect(t).toContain("Recent messages could not be read.");
    expect(t).not.toContain("No messages from contacts yet.");
    expect(t).toContain("Copy Knock Address");
    expect(t).toContain("Knock List");
  });

  it("cuts a long row at three lines and keeps the cut text for the hover card", () => {
    const html = render({ name: "list" }, withRecent(RECENT));
    expect(html).toMatch(/-webkit-line-clamp:\s*3/);
    expect(html).toContain(`data-full-text="${CUT}"`);
  });

  it("makes each row a list item labelled with its device, time and outcome", () => {
    const html = render({ name: "list" }, withRecent([row("t2", "refused", "home-mac", "ruby")]));
    expect(html).toContain(`aria-label="home-mac, ${WHEN}, Refused: not allowed to message ruby"`);
  });

  it("gives each row a 44 px touch target on touch screens", () => {
    expect(render({ name: "list" }, withRecent(RECENT))).toMatch(/<li[^>]*pointer-coarse:min-h-11/);
  });

  it("shows only the rows of the contact whose view is open", () => {
    const t = text(render({ name: "contact", key: KEY }, withRecent(RECENT)));
    expect(t).toContain("Recent");
    expect(t).toContain("Refused: not allowed to message ruby");
    expect(t).not.toContain("Waiting for lapis");
  });

  it("keeps the messages of a removed device out of the view of a new one with its name", () => {
    const removed = row("t4", "waiting", "home-mac", "lapis", "From the old one", "99".repeat(32));
    const t = text(render({ name: "contact", key: KEY }, withRecent([removed])));
    expect(t).toContain("No messages from contacts yet.");
    expect(t).not.toContain("From the old one");
  });

  it("says no messages yet in a contact's view when none of its rows are kept", () => {
    const t = text(render({ name: "contact", key: KEY }, withRecent([row("t3", "waiting", "bob-desk")])));
    expect(t).toContain("No messages from contacts yet.");
  });

  it("never tells a person to type a command", () => {
    expect(text(render({ name: "list" }, withRecent(RECENT)))).not.toContain("/connect");
  });
});

describe("a cut Recent row reads its full text once, on hover or tap (#3074)", () => {
  let host: HTMLDivElement;
  let root: Root;

  const fullText = () => Promise.resolve({ ok: true, message: FULL });
  const gone = () => Promise.resolve({ ok: false, message: "This message is no longer kept." });

  beforeEach(() => {
    (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
    vi.useFakeTimers();
    window.matchMedia = vi.fn().mockImplementation(() => ({
      matches: false,
      addEventListener: () => {},
      removeEventListener: () => {},
    }));
    host = document.createElement("div");
    document.body.append(host);
    root = createRoot(host);
  });

  afterEach(async () => {
    await act(async () => root.unmount());
    host.remove();
    vi.useRealTimers();
  });

  async function openCard(reply: () => Promise<{ ok: boolean; message?: string }> = fullText) {
    const api = {
      getPanel: vi.fn(async () => ({ knocks: withRecent(RECENT) })),
      panelAction: vi.fn(reply),
    };
    await act(async () => {
      root.render(
        <TooltipProvider>
          <SessionKnocks api={api as unknown as EngineApi} sessionId="s1" counts={{ ringing: 0, missed: 0 }} />
        </TooltipProvider>,
      );
    });
    const toggle = document.querySelector<HTMLButtonElement>('button[aria-controls="session-knocks-card"]');
    if (!toggle) throw new Error("Missing the Knocks row");
    await act(async () => toggle.click());
    await act(async () => {});
    return api;
  }

  const recentRow = (label: string) => {
    const found = [...document.querySelectorAll("li")].find((item) => item.textContent?.includes(label));
    if (!found) throw new Error(`Missing the Recent row that shows ${label.slice(0, 12)}`);
    return found;
  };
  async function hover(label: string) {
    await act(async () => {
      recentRow(label).dispatchEvent(new Event("pointerover", { bubbles: true }));
    });
    await act(async () => {});
  }
  async function tap(label: string) {
    await act(async () => {
      recentRow(label).click();
    });
    await act(async () => {});
  }
  const readsOf = (api: { panelAction: { mock: { calls: unknown[][] } } }) =>
    api.panelAction.mock.calls.filter((call) => call[2] === "message");

  it("reads nothing when the card opens or refreshes", async () => {
    const api = await openCard();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000);
    });
    expect(api.getPanel.mock.calls.length).toBeGreaterThan(1);
    expect(readsOf(api)).toEqual([]);
  });

  it("reads a cut row once on hover, then shows the full text", async () => {
    const api = await openCard();
    await hover(CUT);
    await hover(CUT);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000);
    });
    expect(readsOf(api)).toEqual([["s1", "connect-knocks", "message", { id: "t1" }]]);
    expect(document.body.textContent).toContain("and the end.");
  });

  it("reads a cut row on tap, and only once", async () => {
    const api = await openCard();
    await tap(CUT);
    await tap(CUT);
    expect(readsOf(api)).toHaveLength(1);
  });

  it("reads each cut row for itself, and never a row that was not cut", async () => {
    const api = await openCard();
    await hover(CUT);
    await hover(cut("bravo"));
    await hover("Are you free Friday?");
    expect(readsOf(api).map((call) => call[3])).toEqual([{ id: "t1" }, { id: "t3" }]);
  });

  it("says the message is gone when the panel no longer keeps it", async () => {
    await openCard(gone);
    await hover(CUT);
    expect(document.body.textContent).toContain("This message is no longer kept.");
  });

  it("keeps the preview when the read fails, and asks again on the next hover", async () => {
    const api = await openCard(() => Promise.reject(new Error("offline")));
    await hover(CUT);
    await hover(CUT);
    expect(readsOf(api)).toHaveLength(2);
    expect(document.body.textContent).toContain(CUT.slice(0, 40));
    expect(document.body.textContent).not.toContain("no longer kept");
  });
});
