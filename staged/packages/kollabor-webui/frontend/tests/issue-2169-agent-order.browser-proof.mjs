import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { createServer } from "vite";
import { chromium } from "playwright-core";

const output = process.argv[2];
assert.ok(output);
fs.mkdirSync(output, { recursive: true });
const vite = await createServer({ configLoader: "runner", cacheDir: path.join(output, "vite-cache"), server: { host: "127.0.0.1", port: 0 }, logLevel: "error" });
await vite.listen();
const base = `http://127.0.0.1:${vite.httpServer.address().port}`;
const now = Math.floor(Date.now() / 1000);
const agents = ["Amber", "Beryl", "Coral", "Diamond", "Emerald", "Flint"].map((name, index) => ({ session_id: name, identity: name, name, agent: "default", workspace: index < 3 ? "/project-one" : "/project-two", active: true, last_activity: now - (6 - index) * 60 }));
const browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_PATH || undefined });
try {
  for (const width of [390, 1440]) for (const theme of ["light", "dark"]) {
    agents[0].last_activity = now - 360;
    const context = await browser.newContext({ viewport: { width, height: 900 }, colorScheme: theme });
    await context.addInitScript(() => {
      localStorage.setItem("kollab.setup-guide.v1", JSON.stringify({ step: "done", dismissed: true }));
      localStorage.setItem("kollab.whats-new.v1", JSON.stringify({ seenVersion: "999.999.999" }));
    });
    const page = await context.newPage();
    page.setDefaultTimeout(120_000); // the first page builds the whole app
    await page.route("**/*", (route) => {
      const request = route.request();
      const url = new URL(request.url());
      if (["fetch", "xhr"].includes(request.resourceType()) || url.pathname.endsWith("/events")) {
        const p = url.pathname.replace(/^\/relay\/v1\/phone/, "").replace(/^\/api/, "");
        let body = {};
        if (p === "/sessions") body = { sessions: agents, discovered: [], offline: [], hidden: [], order: [], network: { device: "Studio", folder: "/project-one", live: true, remote: [], contacts: [], networks: [] } };
        else if (p === "/profiles") body = { active: "default", providers: [], profiles: [] };
        else if (p === "/plugins") body = { plugins: [] };
        else if (p.endsWith("/history")) body = { history: [], source: "mirror", stale: false };
        else if (p.endsWith("/permissions")) body = { pending_prompts: [], approval_mode: "trust_all" };
        return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body), headers: { "access-control-allow-origin": "*" } });
      }
      return url.origin === base ? route.continue() : route.abort();
    });
    await page.goto(`${base}/relay/v1/phone/`, { waitUntil: "commit" });
    await page.waitForLoadState("domcontentloaded");
    if (width === 390) await page.getByRole("button", { name: /sidebar/i }).first().click();
    await page.getByText("Amber", { exact: true }).first().waitFor();
    const names = await page.locator(".dock-folder .dock-name").allTextContents();
    assert.deepEqual(names, ["Coral", "Beryl", "Amber", "Flint", "Emerald", "Diamond"]);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
    if (theme === "light") await page.evaluate(() => document.documentElement.classList.remove("dark"));
    assert.equal(await page.evaluate(() => document.documentElement.classList.contains("dark")), theme === "dark");
    const image = `agent-order-${width}-${theme}.png`;
    await page.screenshot({ path: path.join(output, image) });
    console.log(`${width} ${theme}: ${names.length} agents; no horizontal overflow; ${image}`);
    if (width === 390 && theme === "light") {
      agents[0].last_activity = Math.floor(Date.now() / 1000) - 60;
      await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
      await page.waitForFunction(() => document.querySelector('[aria-label="Amber"] .dock-summary')?.textContent?.includes("1m Ago"));
      assert.deepEqual(await page.locator(".dock-folder .dock-name").allTextContents(), names);
      await page.keyboard.press("Escape");
      await page.locator('[data-mobile="true"]').waitFor({ state: "hidden" });
      await page.getByRole("button", { name: /sidebar/i }).first().click();
      await page.getByText("Amber", { exact: true }).first().waitFor();
      assert.equal((await page.locator(".dock-folder .dock-name").allTextContents())[0], "Amber");
      console.log("390 light: order stayed fixed while open and refreshed on reopening");
    }
    await context.close();
  }
} finally {
  await browser.close();
  await vite.close();
}
