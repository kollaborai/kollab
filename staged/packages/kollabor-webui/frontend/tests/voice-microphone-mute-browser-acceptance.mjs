/**
 * Usage: node tests/voice-microphone-mute-browser-acceptance.mjs [built-output-dir]
 * Renders both real microphone-control states without starting Kollab or its engine.
 */
import assert from "node:assert/strict";
import { mkdir, readdir, readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { chromium } from "playwright-core";
import { createServer } from "vite";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const outputRoot = path.resolve(process.argv[2] ?? path.join(frontendRoot, "dist"));
const proofRoot = path.join(outputRoot, "ui-proof");
const assetRoot = path.join(outputRoot, "assets");
const cssAssets = (await readdir(assetRoot)).filter((name) => name.endsWith(".css"));
assert.ok(cssAssets.length, `No built CSS found under ${assetRoot}; run npm run build first.`);
const css = (await Promise.all(cssAssets.map((name) => readFile(path.join(assetRoot, name), "utf8")))).join("\n");
const vite = await createServer({
  root: frontendRoot,
  configFile: path.join(frontendRoot, "vite.config.ts"),
  server: { middlewareMode: true },
  appType: "custom",
});
let browser;
try {
  const { VoiceMicrophoneControl } = await vite.ssrLoadModule("/src/voice/voice-room.tsx");
  await mkdir(proofRoot, { recursive: true });
  browser = await chromium.launch({ headless: true });
  const page = await browser.newPage({ viewport: { width: 760, height: 240 } });

  for (const state of [
    { muted: false, status: "Microphone on", file: "voice-microphone-on.png" },
    { muted: true, status: "Microphone muted", file: "voice-microphone-muted.png" },
  ]) {
    const markup = renderToStaticMarkup(createElement(VoiceMicrophoneControl, {
      muted: state.muted,
      onToggle: () => undefined,
    }));
    await page.setContent(`<!doctype html><html lang="en"><head><meta charset="utf-8"><style>${css}</style></head><body class="bg-background p-8 text-foreground"><main>${markup}</main></body></html>`);
    const button = page.getByRole("button", { name: "Microphone", exact: true });
    assert.equal(await button.count(), 1, `The microphone control is missing or inaccessible`);
    assert.equal(await button.getAttribute("aria-pressed"), String(state.muted));
    await page.getByRole("status").getByText(state.status, { exact: true }).waitFor();
    await page.screenshot({ path: path.join(proofRoot, state.file), fullPage: true });
    process.stdout.write(`Saved ${state.file}\n`);
  }
} finally {
  await browser?.close();
  await vite.close();
}
