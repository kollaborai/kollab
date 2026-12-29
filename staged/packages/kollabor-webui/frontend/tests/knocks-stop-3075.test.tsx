import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { TooltipProvider } from "../src/components/ui/tooltip";
import { KnocksCardBody, type KnocksView } from "../src/components/shell/SessionKnocks";
import { callCovers, type KnocksCardData } from "../src/knocks-card";

const ROUTE = "0011223344556677";
const KEY = "cd".repeat(32);
const data = (state: "ringing" | "redialing" | null): KnocksCardData => ({
  address: "", domain: "kollabor.ai", mode: "everyone", online: true, ringing: [], missed: [], expected: [], blocked: [],
  calls: state ? [{ route: ROUTE, target: `kollabor.ai/c/${ROUTE}`, state, left: 48 }] : [],
  contacts: [{ key: KEY, device: "home-mac", route: ROUTE, agents: [] }],
});
const show = (view: KnocksView, state: "ringing" | "redialing" | null) =>
  renderToStaticMarkup(
    <TooltipProvider>
      <KnocksCardBody data={data(state)} view={view} busy="" message="" surface="panel" onView={() => {}} onAct={() => {}} onClose={() => {}} onCopy={() => {}} copied={false} />
    </TooltipProvider>,
  ).replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");

describe("a knock you placed has a button to stop it (#3075)", () => {
  it("shows the countdown and Stop Redialing on the device's own view", () => {
    const seen = show({ name: "contact", key: KEY }, "redialing");
    expect(seen).toContain("Redialing in 0:48");
    expect(seen).toContain("Stop Redialing");
  });

  it("says Stop Knocking while it rings, and names a known device in the list", () => {
    const seen = show({ name: "list" }, "ringing");
    expect(seen).toContain("Stop Knocking");
    expect(seen).not.toContain(`kollabor.ai/c/${ROUTE}`);
  });

  it("offers no stop when nothing is being called", () => {
    expect(show({ name: "contact", key: KEY }, null)).not.toContain("Stop");
  });

  it("lets the live row replace the result line about the same call", () => {
    expect(callCovers(data("redialing"), `Kollabor.ai/c/${ROUTE} unavailable. redialing for 1h, next in 1:00.`)).toBe(true);
    expect(callCovers(data("redialing"), "Blocked friend-desk.")).toBe(false);
    expect(callCovers(data(null), `Kollabor.ai/c/${ROUTE} busy. try again later.`)).toBe(false);
  });

  it("never tells a sidebar contact's owner to type /connect", () => {
    const file = path.join(path.dirname(fileURLToPath(import.meta.url)), "../src/components/shell/AppSidebar.tsx");
    const source = readFileSync(file, "utf8").replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");
    expect(source).not.toContain("/connect");
    expect(source).toContain("onClick={() => onOpenContact(contact)}");
  });
});
