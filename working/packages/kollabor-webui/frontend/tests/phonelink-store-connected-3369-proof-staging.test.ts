import { readFileSync } from "node:fs";
import { expect, it } from "vitest";

const buildStoreSource = readFileSync(new URL("../scripts/build-store.mjs", import.meta.url), "utf8");
const connectedProofSource = readFileSync(
  new URL("./phonelink-store-connected-2559-browser-proof.mjs", import.meta.url),
  "utf8",
);

it("stages the terminal-agent phone restore proof outside the worktree build output", () => {
  expect(buildStoreSource).toContain("KOLLAB_STORE_OUT");
  expect(connectedProofSource).toContain('scripts/build-store.mjs');
  expect(connectedProofSource).toContain("KOLLAB_STORE_OUT: storeRoot");
  expect(connectedProofSource).toContain("KOLLAB_TEST_LOADER_DIR: storeRoot");
  expect(connectedProofSource).not.toContain('path.join(mobileRoot, "dist/phonelink")');
  expect(connectedProofSource).toContain('KOLLAB_TEST_TERMINAL_AGENT: "1"');
  expect(connectedProofSource).toContain('assert.equal(await page.getByRole("dialog").count(), 0');
  expect(connectedProofSource).toContain('await threadViewport.waitFor({ state: "visible"');
});
