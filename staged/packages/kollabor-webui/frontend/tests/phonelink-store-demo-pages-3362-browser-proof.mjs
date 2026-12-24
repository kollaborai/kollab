// Run after `npm run build:store` with:
//   node tests/phonelink-store-demo-pages-3362-browser-proof.mjs [screenshot-dir]
// CHROME_PATH optionally selects a Chromium executable.
// Opens the store app's demo and every page of it that once read as unfinished (#3362).
import assert from "node:assert/strict";
import { mkdir, readFile } from "node:fs/promises";
import { createServer } from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const mobileRoot = path.resolve(frontendRoot, "../../../desktop/mobile");
const shots = path.resolve(process.argv[2] ?? path.join(frontendRoot, "dist/phonelink-store-proof"));
const UNFINISHED = /not built yet|not in the demo|demo is read-only|couldn.t load|could not load|connecting/i;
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
    const phone = viewport.width < 768;
    const context = await browser.newContext({ viewport, isMobile: phone, hasTouch: true, colorScheme: "dark", reducedMotion: "reduce" });
    const page = await context.newPage();
    page.setDefaultTimeout(60_000); // a busy CI machine is slow, not wrong
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await page.goto(`http://127.0.0.1:${server.address().port}/index.html?demo=1`);
    await page.getByRole("textbox", { name: "Message input" }).waitFor();

    const button = (name) => page.getByRole("button", { name, exact: true }).first();
    const settings = page.getByRole("dialog");
    /** Waits for the page's own text, then checks that nothing on it reads as unfinished. */
    const check = async (name, place, text) => {
      await place.getByText(text).first().waitFor();
      assert.doesNotMatch(await place.innerText(), UNFINISHED, `${name} at ${size}`);
      await page.waitForTimeout(500);
      await page.screenshot({ path: path.join(shots, `3362-${name}-${size}.png`), animations: "disabled" });
    };
    const openArea = async (name) => {
      const back = button("Back to settings areas");
      if (await back.isVisible()) await back.click();
      await settings.getByRole("navigation").getByRole("button", { name, exact: true }).click();
    };

    await button("Open Builder Properties").click();
    for (const [area, text] of [
      ["Agent Type", "No shared types yet."],
      ["Tools", "All available tools are enabled for this agent."],
      ["Skills", "No skills found."],
      ["MCP Servers", "No MCP servers are listed for this chat."],
      ["Plugins", "Agents share their plugins."],
    ]) {
      await openArea(area);
      await check(`agent-${area.toLowerCase().replace(" ", "-")}`, settings, text);
    }
    if (phone) await button("Back to settings areas").click();
    await button("App Settings").click();
    for (const area of ["Providers", "Configuration", "Network", "PhoneLink", "Voice", "Plugins", "Prompts", "Schedules", "Goals"]) {
      await openArea(area);
      await check(`app-${area.toLowerCase()}`, settings, `Pair a computer to use ${area}.`);
    }
    await button("Close").click();

    const main = page.getByRole("main");
    for (const [tab, text] of [["Terminal", "3 passed in 0.28s"], ["Gallery", "No artifacts yet."], ["Git", "reload.py"]]) {
      await button("Session Controls").click();
      await button(tab).click();
      if (tab === "Git" && phone) await button("Files sidebar").click();
      await check(tab.toLowerCase(), main, text);
    }
    assert.deepEqual(errors, [], `page errors at ${size}`);
    await context.close();
    console.log(`PASS: every page of the demo is finished at ${size}`);
  }
} finally {
  await browser.close();
  server.close();
}
