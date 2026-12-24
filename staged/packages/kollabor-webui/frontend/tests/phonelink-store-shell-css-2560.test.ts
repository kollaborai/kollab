import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// The store shell (desktop/mobile/index.html) draws its pairing screens into #app and
// #kollab-phone-shell. The bundled phone app renders into #root on the same page, so a
// shell rule that is not scoped to the shell's own containers also restyles the chat:
// a bare `main` rule once shrank the chat column to 0 px wide (#2560).
const html = readFileSync(new URL("../../../../desktop/mobile/index.html", import.meta.url), "utf8");
const css = html.match(/<style>([\s\S]*?)<\/style>/)?.[1] ?? "";
const PAGE = /^(html|body)(\.[\w-]+)?( body)?$/;
const SHELL = /^:where\(#app, #kollab-phone-shell\) /;

describe("store shell CSS stays out of the phone app (#2560)", () => {
  it("scopes every shell rule to the shell's own containers", () => {
    const selectors = [...css.replace(/\/\*[\s\S]*?\*\//g, "").matchAll(/([^{}]+)\{[^}]*\}/g)].flatMap((rule) =>
      rule[1].split(",").map((selector) => selector.trim()).filter(Boolean),
    );
    expect(selectors.length).toBeGreaterThan(10);

    // Selectors inside :where(...) contain a comma, so rejoin the two halves first.
    const joined: string[] = [];
    for (const selector of selectors) {
      if (joined.length && joined[joined.length - 1].endsWith(":where(#app")) {
        joined[joined.length - 1] += `, ${selector}`;
      } else joined.push(selector);
    }
    const leaking = joined.filter((selector) => !PAGE.test(selector) && !SHELL.test(selector));
    expect(leaking).toEqual([]);
  });
});
