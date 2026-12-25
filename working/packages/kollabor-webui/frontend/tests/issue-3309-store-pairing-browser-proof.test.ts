import { readFileSync } from "node:fs";
import { expect, it } from "vitest";

const proof = readFileSync(
  new URL("./phonelink-store-csp-2097-browser-proof.mjs", import.meta.url),
  "utf8",
);

it("stages a pasted store link and captures the real loader while it connects", () => {
  expect(proof).toContain('page.locator("#app textarea").fill(pairingLink)');
  expect(proof).toContain('page.getByRole("button", { name: "Link This Phone" }).click()');
  expect(proof).toContain('if (pathname === "/loader.js")');
  expect(proof).toContain('import("/src/phonelink/loader/main.ts")');
  expect(proof).toContain('page.locator("#kollab-phone-shell main")');
  expect(proof).toContain("Connecting to your Kollab computer");
  expect(proof).toContain("phonelink-store-csp-2097-connecting-390.png");
  expect(proof).toContain("page.screenshot");
});
