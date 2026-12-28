import { readFileSync } from "node:fs";
import { expect, it } from "vitest";

const proof = readFileSync(
  new URL("./phonelink-store-connected-2559-browser-proof.mjs", import.meta.url),
  "utf8",
);

it("waits for the connection-state layout before checking and saving its screenshot", () => {
  const start = proof.indexOf("const lineSays = async");
  const end = proof.indexOf('await page.evaluate(() => { window.__relayDown = true;', start);
  const lineSays = proof.slice(start, end);
  const layoutWait = lineSays.indexOf("await page.waitForFunction");
  const geometrySnapshot = lineSays.indexOf("const { box, bar } = await layout.jsonValue()");
  const screenshot = lineSays.indexOf("await page.screenshot");

  expect(start).toBeGreaterThanOrEqual(0);
  expect(end).toBeGreaterThan(start);
  expect(layoutWait).toBeGreaterThanOrEqual(0);
  expect(layoutWait).toBeLessThan(geometrySnapshot);
  expect(geometrySnapshot).toBeLessThan(screenshot);
  expect(lineSays).toContain("getBoundingClientRect().height > 0");
  expect(lineSays).toContain("phonelink-connection-2173-${name}-390.png");
});
