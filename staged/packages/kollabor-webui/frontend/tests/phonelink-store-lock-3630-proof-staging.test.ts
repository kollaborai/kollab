import { readFileSync } from "node:fs";
import { expect, it } from "vitest";

const proofSource = readFileSync(
  new URL("./phonelink-store-lock-3630-browser-proof.mjs", import.meta.url),
  "utf8",
);

it("stages the packaged phone app before checking the lock over open pages", () => {
  expect(proofSource).toContain('scripts/build-store.mjs');
  expect(proofSource).toContain('["--outDir", storeRoot]');
  expect(proofSource).toContain('path.join(storeRoot, "dist/phonelink/app")');
  expect(proofSource).toContain('["index.html", "app.js", "invite.js"]');
  expect(proofSource).toContain('await lockCovers(what)');
  expect(proofSource).toContain('"the agent list"');
  expect(proofSource).toContain('"the settings page"');
});
