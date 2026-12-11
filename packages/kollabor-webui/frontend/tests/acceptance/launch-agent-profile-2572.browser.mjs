import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { chromium } from "playwright-core";
import { createServer } from "vite";

const scriptDir = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(scriptDir, "../..");
const screenshotDir = "/home/almazan/backups/claude-work/2572-writer/shots";
const widths = [1280, 820, 390];
const themes = ["dark", "light"];
const executablePath = process.env.CHROME_PATH ?? "/usr/bin/chromium";

async function finishAnimations(page) {
  await page.evaluate(() => document.getAnimations().forEach((animation) => animation.finish()));
}

async function assertNoHorizontalOverflow(page, width, theme) {
  assert.equal(
    await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
    true,
    `document width overflowed at ${width}px in ${theme} theme`,
  );
}

async function main() {
  await mkdir(screenshotDir, { recursive: true });
  const vite = await createServer({
    root: frontendRoot,
    configFile: path.join(frontendRoot, "vite.config.ts"),
    clearScreen: false,
    logLevel: "error",
    server: { host: "127.0.0.1", port: 0, strictPort: false },
  });
  let browser;
  try {
    await vite.listen();
    const address = vite.httpServer?.address();
    assert.ok(address && typeof address !== "string", "Vite did not bind a local port");
    browser = await chromium.launch({ headless: true, executablePath });
    const origin = `http://127.0.0.1:${address.port}`;
    for (const width of widths) {
      const page = await browser.newPage({ viewport: { width, height: width === 390 ? 844 : 900 } });
      await page.goto(`${origin}/tests/acceptance/launch-agent-profile-2572.html`, { waitUntil: "domcontentloaded" });
      await page.getByRole("heading", { name: "Launch Lapis", exact: true }).waitFor();
      assert.equal(await page.getByText("Lead · Planner type", { exact: true }).count(), 1);

      for (const theme of themes) {
        await page.evaluate((mode) => document.documentElement.classList.toggle("dark", mode === "dark"), theme);
        await assertNoHorizontalOverflow(page, width, theme);
        const profile = page.locator("#agent-launch-profile");
        await profile.click();
        await page.getByRole("option", { name: /Opus Max/ }).click();
        await assertNoHorizontalOverflow(page, width, theme);
        await finishAnimations(page);
        await page.screenshot({
          path: path.join(screenshotDir, `launch-agent-profile-2572-${width}-${theme}-selected.png`),
          fullPage: true,
        });

        await profile.click();
        await page.getByRole("listbox").waitFor({ state: "visible" });
        assert.deepEqual(
          (await page.getByRole("option").allInnerTexts()).map((text) => text.trim().split("\n")[0]),
          ["Default", "Opus Max", "Sonnet Fast"],
        );
        await assertNoHorizontalOverflow(page, width, theme);
        await finishAnimations(page);
        await page.screenshot({
          path: path.join(screenshotDir, `launch-agent-profile-2572-${width}-${theme}-options.png`),
          fullPage: true,
        });
        await page.keyboard.press("Escape");
      }
      await page.close();
    }
    console.log(`Launch Agent Profile browser acceptance passed; screenshots saved under ${screenshotDir}.`);
  } finally {
    await browser?.close();
    await vite.close();
  }
}

main().catch((error) => {
  console.error(error?.stack ?? error);
  process.exitCode = 1;
});
