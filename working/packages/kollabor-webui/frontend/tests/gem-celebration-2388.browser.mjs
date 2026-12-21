// Run: node tests/gem-celebration-2388.browser.mjs <output directory>
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import path from "node:path";
import { launchAcceptanceBrowser, openVite } from "./learn-browser-acceptance.mjs";

const output = process.argv[2];
if (!output) throw new Error("Pass an output directory");
await mkdir(output, { recursive: true });
const { server, baseUrl } = await openVite({ optimizeDeps: { entries: ["tests/gem-celebration-2388-fixture.ts"] } });
const browser = await launchAcceptanceBrowser();
try {
  const page = await browser.newPage({ viewport: { width: 600, height: 500 } });
  await page.route("**/gem-celebration-proof.html", (route) => route.fulfill({
    contentType: "text/html",
    body: '<!doctype html><title>Celebration while work resumes</title><main style="text-align:center"><h1>Work resumed during Victory Jump</h1><canvas style="width:360px;height:360px"></canvas></main><script type="module" src="/tests/gem-celebration-2388-fixture.ts"></script>',
  }));
  await page.goto(`${baseUrl}/gem-celebration-proof.html`);
  await page.waitForFunction(() => typeof window.startCelebration === "function");
  await page.evaluate(() => window.startCelebration());
  await page.waitForFunction(() => window.celebration?.().play === "victory-jump");
  const state = await page.evaluate(() => window.celebration());
  assert.equal(state.activity, "typing");
  assert.equal(state.shown, "dance");
  await page.screenshot({ path: path.join(output, "gem-celebration-2388.png") });
  console.log("gem celebration browser proof: PASS");
} finally {
  await browser.close();
  await server.close();
}
