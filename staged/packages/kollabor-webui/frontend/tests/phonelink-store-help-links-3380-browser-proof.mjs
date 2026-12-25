// Run after `npm run build:store` with:
//   node tests/phonelink-store-help-links-3380-browser-proof.mjs [screenshot-dir]
// CHROME_PATH optionally selects a Chromium executable.
// The store app links to the privacy policy and to support, before and after a computer is paired, and asks before
// messages can reach an AI provider (#3380).
import assert from "node:assert/strict";
import { mkdir, readFile } from "node:fs/promises";
import { createServer } from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const mobileRoot = path.resolve(frontendRoot, "../../../desktop/mobile");
const shots = path.resolve(process.argv[2] ?? path.join(frontendRoot, "dist/phonelink-store-proof"));
const types = { ".css": "text/css", ".html": "text/html", ".js": "text/javascript", ".json": "application/json", ".png": "image/png" };

const server = createServer(async (request, response) => {
  const file = path.join(mobileRoot, new URL(request.url, "http://127.0.0.1").pathname);
  const body = await readFile(file).catch(() => null);
  response.writeHead(body ? 200 : 404, { "Content-Type": types[path.extname(file)] ?? "application/octet-stream" });
  response.end(body ?? undefined);
});
await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
await mkdir(shots, { recursive: true });
const browser = await chromium.launch({
  ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}),
  args: process.platform === "linux" ? ["--no-sandbox"] : [],
});

try {
  for (const viewport of [{ width: 390, height: 844 }, { width: 820, height: 1180 }]) {
    const size = `${viewport.width}x${viewport.height}`;
    const context = await browser.newContext({
      viewport, isMobile: viewport.width < 768, hasTouch: true, colorScheme: "dark", reducedMotion: "reduce",
    });
    await context.route("https://kollabor.ai/**", (route) => route.fulfill({ body: "ok" })); // never the real site
    const page = await context.newPage();
    page.setDefaultTimeout(60_000); // a busy CI machine is slow, not wrong
    const shot = (name) => page.screenshot({ path: path.join(shots, `3380-${name}-${size}.png`), animations: "disabled" });
    /** Taps the link and checks the address that the phone's browser gets. */
    const opens = async (link, address) => {
      const [tab] = await Promise.all([page.waitForEvent("popup"), link.click()]);
      await tab.waitForURL(address);
      await tab.close();
    };

    await page.goto(`http://127.0.0.1:${server.address().port}/index.html`);
    const privacy = page.getByRole("link", { name: "Privacy Policy" });
    await privacy.waitFor();
    assert.ok((await privacy.boundingBox()).height >= 44, "the link is large enough to tap");
    await shot("start");
    await opens(privacy, "https://kollabor.ai/privacy");

    await page.getByRole("button", { name: "Pair a Computer" }).click();
    const agree = page.getByRole("button", { name: "Agree and Continue" });
    await agree.waitFor();
    await shot("consent");
    for (const control of [agree, page.getByRole("button", { name: "Not Now" }), privacy])
      assert.ok((await control.boundingBox()).height >= 44, "each choice is large enough to tap");
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), "nothing is cut off sideways");
    await agree.click();
    await page.getByRole("button", { name: "Scan QR Code" }).waitFor();

    await page.goto(`http://127.0.0.1:${server.address().port}/index.html?demo=1`);
    await page.getByRole("textbox", { name: "Message input" }).waitFor();
    for (const [name, address] of [["Support", "https://kollabor.ai/support"], ["Privacy Policy", "https://kollabor.ai/privacy"]]) {
      const help = page.getByRole("button", { name: "Help", exact: true });
      if (!(await help.isVisible())) await page.getByRole("button", { name: "Toggle Sidebar" }).first().click();
      await help.click();
      const item = page.getByRole("menuitem", { name, exact: true });
      await item.waitFor();
      if (name === "Support") await shot("help");
      await opens(item, address);
      await page.getByRole("menu").waitFor({ state: "detached" });
    }
    await context.close();
    console.log(`PASS: privacy policy and support open from the app at ${size}`);
  }
} finally {
  await browser.close();
  server.close();
}
