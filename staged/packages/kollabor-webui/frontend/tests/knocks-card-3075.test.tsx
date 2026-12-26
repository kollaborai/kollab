import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import type { AgentNetwork } from "../src/api";
import { TooltipProvider } from "../src/components/ui/tooltip";
import { KnocksCardBody, type KnocksView } from "../src/components/shell/SessionKnocks";
import { knockNotice } from "../src/knock-notice";
import { type KnocksCardData, knockCounts } from "../src/knocks-card";

const DATA: KnocksCardData = {
  address: "kollabor.ai/c/2de7f5747c678184",
  domain: "kollabor.ai",
  mode: "everyone",
  online: true,
  ringing: [{ id: "r1", device: "friend-desk", text: "Can we put Friday 3 PM on the calendar?", left: 271 }],
  calls: [],
  missed: [{ id: "m1", device: "bob-desk", text: "hello", at: 1_800_000_000 }],
  expected: ["fedcba9876543210"],
  blocked: [],
  contacts: [
    { key: "cd".repeat(32), device: "home-mac", route: "0011223344556677", agents: [{ name: "lapis", allowed: true, online: true }, { name: "ruby", allowed: false, online: false }] },
  ],
};

const render = (view: KnocksView, data: KnocksCardData | null = DATA) =>
  renderToStaticMarkup(
    <TooltipProvider>
      <KnocksCardBody data={data} view={view} busy="" message="" surface="panel" onView={() => {}} onAct={() => {}} onClose={() => {}} onCopy={() => {}} copied={false} />
    </TooltipProvider>,
  );
const text = (html: string) => html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");

describe("Knocks card in the session panel (#3075)", () => {
  it("offers Copy Knock Address without printing the address", () => {
    const html = render({ name: "list" });
    expect(text(html)).toContain("Copy Knock Address");
    expect(html).not.toContain("2de7f5747c678184");
  });

  it("knocks a pasted address with a Knock button", () => {
    const html = render({ name: "list" });
    expect(html).toContain('placeholder="Paste an address"');
    expect(text(html)).toMatch(/\bKnock\b/);
  });

  it("lists Expect A Knock, the Knock List and missed knocks", () => {
    const t = text(render({ name: "list" }));
    expect(t).toContain("Expect A Knock");
    expect(t).toContain("Knock List");
    expect(t).toContain("home-mac");
    expect(t).toContain("bob-desk");
  });

  it("walks a ringing knock through accepting, then choosing agents", () => {
    const first = text(render({ name: "ring", id: "r1", step: 1 }));
    expect(first).toContain("friend-desk is knocking");
    expect(first).toContain("Step 1 of 2");
    expect(first).toMatch(/Accept[\s\S]*Decline[\s\S]*Block/);
    // Step 1 adds the device; which agents it may message is step 2, so the question says only that.
    expect(first).toContain("Step 1 of 2 · Add this device?");
    expect(first).toContain("Next, you choose which agents it may message.");
    expect(first).not.toContain("Let them in?");
    const second = text(render({ name: "ring", id: "r1", step: 2, device: "home-mac" }));
    expect(second).toContain("Step 2 of 2");
    expect(second).toContain("lapis");
    expect(second).toContain("Done");
  });

  it("cuts a knock's text at three lines and keeps the whole text for the hover card", () => {
    const html = render({ name: "ring", id: "r1", step: 1 });
    expect(html).toMatch(/-webkit-line-clamp:\s*3/);
    expect(html).toContain('data-full-text="Can we put Friday 3 PM on the calendar?"');
  });

  it("offers the three trust choices, and still not Agent Decides or Let In Once", () => {
    const t = text(render({ name: "contact", key: "cd".repeat(32) }));
    expect(t).toContain("Who Sees Their Messages First");
    expect(t).toContain("Always Allow");
    expect(t).toContain("Ask Me");
    expect(t).not.toMatch(/Agent Decides|Let In Once/);
  });

  it("opens Expect A Knock with its own field", () => {
    const html = render({ name: "expect" });
    expect(text(html)).toContain("Expect A Knock");
    expect(html).toContain("fedcba9876543210");
  });

  it("says so when knocks are unavailable", () => {
    expect(text(render({ name: "list" }, null))).toContain("Knocks are unavailable");
  });
});

describe("knock counts for one folder (#3075)", () => {
  const network: AgentNetwork = {
    device: "mac",
    remote: [],
    networks: [
      { id: "a", name: "a", devices: [], folder: "/work", knocks: { ringing: ["friend-desk"], missed: 2, notices: [] } },
      { id: "b", name: "b", devices: [], folder: "/other", knocks: { ringing: [], missed: 5, notices: [] } },
    ],
  };
  it("counts the folder's own network only", () => {
    expect(knockCounts(network, "/work")).toEqual({ ringing: 1, missed: 2, waiting: 0 });
    expect(knockCounts(network, "/none")).toBeNull();
  });
  it("shows the row for a networked folder with nothing waiting", () => {
    // The hub leaves the knock summary out when nothing rings or was missed; the address and Knock are still needed.
    const quiet: AgentNetwork = { device: "mac", remote: [], networks: [{ id: "a", name: "a", devices: [], folder: "/work" }] };
    expect(knockCounts(quiet, "/work")).toEqual({ ringing: 0, missed: 0, waiting: 0 });
  });
});

describe("the ringing notice says View (#3075)", () => {
  it("offers View, which opens the session panel's Knocks card", () => {
    const network: AgentNetwork = { device: "mac", remote: [], networks: [{ id: "a", name: "a", devices: [], knocks: { ringing: ["friend-desk"], missed: 0, notices: [] } }] };
    expect(knockNotice(network)?.action).toBe("View");
  });
});

describe("an open card sits outside its row's hover card (#3075)", () => {
  // React counts a portaled card as inside whatever wraps the component that draws it, so a hover card wrapped
  // around the whole component opened over the card itself whenever the pointer was on it.
  const src = (file: string) => readFileSync(path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../src/components/shell", file), "utf8");
  it("wraps only the Context row, not the Context card", () => {
    expect(src("SessionPanel.tsx")).not.toMatch(/<MenuHoverCard card=\{MENU_CARDS\.context\}>\s*<div className="w-full"><SessionContextMeter/);
    expect(src("SessionContextMeter.tsx")).toMatch(/<MenuHoverCard card=\{MENU_CARDS\.context\}>/);
  });
  it("wraps only the Knocks row, not the Knocks card", () => {
    expect(src("SessionPanel.tsx")).not.toMatch(/<MenuHoverCard[^>]*>\s*<div className="w-full"><SessionKnocks/);
    expect(src("SessionKnocks.tsx")).toMatch(/<MenuHoverCard card=\{KNOCK_CARDS\.knocks\}>/);
  });
});
