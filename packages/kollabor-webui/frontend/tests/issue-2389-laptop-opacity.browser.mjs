// Render the Super Mode fade and turn without a model provider.
// node tests/issue-2389-laptop-opacity.browser.mjs <output directory>
// CHROME_PATH may name a Chromium executable.
import fs from "node:fs";
import path from "node:path";
import { build } from "vite";
import { chromium } from "playwright-core";

const out = process.argv[2];
if (!out) throw new Error("Pass an output directory.");
fs.mkdirSync(out, { recursive: true });
const source = `import { drawProps } from '/src/components/gems/gem-props';
      const canvas = document.querySelector('canvas');
      const ctx = canvas.getContext('2d');
      const frames = [[0, 1], [0.2, 1], [0.2, -1], [1, -1], [0.2, -1], [0, 1]];
      frames.forEach(([dual, facing], i) => {
        const x = 35 + i * 190;
        ctx.fillStyle = '#ddd'; ctx.font = '15px sans-serif';
        ctx.fillText(['Before', 'Entering', 'Turn', 'Both present', 'Exiting', 'After'][i], x, 30);
        ctx.fillText('Facing ' + (facing > 0 ? 'right' : 'left'), x, 53);
        drawProps({ctx, t: 5, since: 2, seed: 1, box: {x: x + 22, y: 75, s: 100}, rgb: [120, 80, 200], desk: 1, deskSide: facing, laptopSide: 1, dual, activity: 'thinking', still: false});
      });`;
const bundle = await build({
  configFile: false,
  plugins: [{ name: "opacity-proof", resolveId: (id) => id === "virtual:proof" ? id : null, load: (id) => id === "virtual:proof" ? source : null }],
  build: { write: false, rollupOptions: { input: "virtual:proof", output: { format: "iife", name: "proof" } } },
});
const browser = await chromium.launch({ headless: true, ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}) });
try {
  const page = await browser.newPage({ viewport: { width: 1180, height: 260 }, deviceScaleFactor: 1 });
  await page.setContent('<body style="margin:0;background:#202128"><canvas width="1180" height="260"></canvas></body>');
  await page.addScriptTag({ content: bundle.output[0].code });
  await page.screenshot({ path: path.join(out, "issue-2389-laptop-opacity.png") });
} finally {
  await browser.close();
}
