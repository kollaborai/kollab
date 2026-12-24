import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

import type { AgentNetwork } from "../src/api";
import { knockNotice } from "../src/knock-notice";

const network = (...knocks: Array<NonNullable<NonNullable<AgentNetwork["networks"]>[number]["knocks"]>>): AgentNetwork => ({
  device: "mac-box",
  remote: [],
  networks: knocks.map((value, index) => ({ id: `net-${index}`, name: `net-${index}`, devices: [], knocks: value })),
});

describe("knock notice (#3037)", () => {
  it("is nothing when no network reports a knock", () => {
    expect(knockNotice(null)).toBeNull();
    expect(knockNotice({ device: "mac-box", remote: [] })).toBeNull();
    expect(knockNotice(network({ ringing: [], missed: 0, notices: [] }))).toBeNull();
  });

  it("names the device that is knocking and offers to answer", () => {
    expect(knockNotice(network({ ringing: ["ana-laptop"], missed: 0, notices: [] }))).toEqual({
      key: "ringing:ana-laptop",
      text: "ana-laptop is knocking.",
      action: "Answer",
    });
  });

  it("counts the others when several knock, across networks", () => {
    const notice = knockNotice(network(
      { ringing: ["ana-laptop", "bob-desk"], missed: 0, notices: [] },
      { ringing: ["cy-phone"], missed: 0, notices: [] },
    ));
    expect(notice?.text).toBe("ana-laptop and 2 more devices are knocking.");
    expect(notice?.key).toBe("ringing:ana-laptop,bob-desk,cy-phone");
  });

  it("shows the latest call outcome when nothing rings", () => {
    const notice = knockNotice(network({
      ringing: [],
      missed: 2,
      notices: [
        { at: 100, text: "kollabor.ai/c/0123456789abcdef unavailable. redialing for 1h, next in 1:00." },
        { at: 160, text: "bob-desk accepted. Its agents appear once it allows them." },
      ],
    }));
    expect(notice).toEqual({
      key: "notice:160:bob-desk accepted. Its agents appear once it allows them.",
      text: "bob-desk accepted. Its agents appear once it allows them.",
      action: "Knocks",
    });
  });

  it("falls back to the missed count", () => {
    expect(knockNotice(network({ ringing: [], missed: 1, notices: [] }))).toEqual({
      key: "missed:1",
      text: "1 missed knock.",
      action: "Knocks",
    });
    expect(knockNotice(network({ ringing: [], missed: 3, notices: [] }))?.text).toBe("3 missed knocks.");
  });

  it("ignores rows a newer or broken engine sends", () => {
    const odd = { ringing: [7, ""], missed: "2", notices: [{ at: "x", text: 3 }] } as unknown as { ringing: string[]; missed: number; notices: { at: number; text: string }[] };
    expect(knockNotice(network(odd))).toBeNull();
  });

  it("says which folder's device the knock is on, so Answer opens that one", () => {
    const quiet = { id: "a", name: "a", devices: [], folder: "/home/me/quiet", knocks: { ringing: [], missed: 1, notices: [] } };
    const live = { id: "b", name: "b", devices: [], folder: "/home/me/live", knocks: { ringing: ["ana-laptop"], missed: 0, notices: [] } };
    expect(knockNotice({ device: "mac-box", remote: [], networks: [quiet, live] })?.folder).toBe("/home/me/live");
    expect(knockNotice({ device: "mac-box", remote: [], networks: [quiet] })?.folder).toBe("/home/me/quiet");
  });

  it("keeps rounded corners outside a chat, where the composer radius is not set", () => {
    // --composer-radius exists only inside the thread; the card also sits at the top of the page.
    const card = readFileSync(path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../src/components/shell/KnockCard.tsx"), "utf8");
    expect(card).not.toContain("rounded-(--composer-radius)");
    expect(card).toContain("rounded-md");
  });
});
