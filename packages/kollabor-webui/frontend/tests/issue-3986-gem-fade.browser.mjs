// Run: node tests/issue-3986-gem-fade.browser.mjs <screenshot-folder>
// Each of the thirteen routines twice on a real canvas: on the left as it is, on the right with half strength set around it.
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import path from "node:path";
import { launchAcceptanceBrowser, openVite } from "./learn-browser-acceptance.mjs";

const output = process.argv[2];
if (!output) throw new Error("Provide a screenshot folder");
await mkdir(output, { recursive: true });
const { server, baseUrl } = await openVite({ optimizeDeps: { entries: ["tests/issue-3986-gem-fade.fixture.ts"] } });
const browser = await launchAcceptanceBrowser();
const html = `<!doctype html><meta name="viewport" content="width=device-width"><title>Gem routines under a fade</title><style>
  body { margin: 16px; background: #0a0a0a; color: #fafafa; font: 13px system-ui, sans-serif }
  #grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(340px, 1fr)); gap: 12px }
  figure { margin: 0 } canvas { width: calc(50% - 4px); max-width: 170px; aspect-ratio: 1; margin-right: 4px; background: #3a3a3a } figcaption { text-transform: capitalize; color: #b4b4b4 }
</style><p>Left: as always. Right: half strength is set around the routine.</p><main id="grid"></main>
<script type="module" src="/tests/issue-3986-gem-fade.fixture.ts"></script>`;
try {
  for (const width of [1280, 390]) {
    const page = await browser.newPage({ viewport: { width, height: 900 } });
    await page.route("**/gem-fade-proof.html", (route) => route.fulfill({ contentType: "text/html", body: html }));
    await page.goto(`${baseUrl}/gem-fade-proof.html`);
    await page.waitForFunction(() => window.fadeProof, null, { timeout: 60_000 });
    const proof = await page.evaluate(() => window.fadeProof);
    await page.screenshot({ path: path.join(output, `issue-3986-gem-fade-${width}.png`), fullPage: true });
    console.log(proof.map(({ name, ratio }) => `${name} ${ratio.toFixed(2)}`).join("\n"));
    assert.equal(proof.length, 13);
    assert.deepEqual(proof.filter(({ whole }) => !whole).map(({ name }) => name), [], "every routine draws something");
    // Layers that lie on each other add up, so half strength leaves a little more than half the paint.
    assert.deepEqual(proof.filter(({ ratio }) => ratio > 0.8).map(({ name }) => name), [], "every routine follows the fade");
    await page.close();
    console.log(`PASS thirteen routines follow a fade at ${width} px`);
  }
} finally {
  await browser.close();
  await server.close();
}
