// Run from the frontend: node tests/issue-3695-lifted-row-dot.browser-proof.mjs <output folder>
// CHROME_PATH optionally selects a Chromium executable.
// Lifts an agent of the list in the web UI with a finger and pulls it aside: no list dot stands where the row was (#3695).
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { createServer } from "vite";
import { chromium } from "playwright-core";

const output = path.resolve(process.argv[2] ?? "lifted-row-proof");
fs.mkdirSync(output, { recursive: true });
const vite = await createServer({
  configLoader: "runner", cacheDir: fs.mkdtempSync(path.join(os.tmpdir(), "lifted-row-vite-")), server: { host: "127.0.0.1", port: 0 }, logLevel: "error",
});
await vite.listen();
const base = `http://127.0.0.1:${vite.httpServer.address().port}`;
const agents = ["Amber", "Beryl"].map((name) => ({ session_id: name, identity: name, name, agent: "default", workspace: "/project-one", active: true }));
const answers = {
  "/sessions": { sessions: agents, discovered: [], offline: [], hidden: [], order: [], network: { device: "Studio", folder: "/project-one", live: true, remote: [], contacts: [], networks: [] } },
  "/profiles": { active: "default", providers: [], profiles: [] },
  "/plugins": { plugins: [] },
};
const answer = (route) => {
  const request = route.request(), url = new URL(request.url()), name = url.pathname.replace(/^\/api/, "");
  if (!["fetch", "xhr"].includes(request.resourceType()) && !name.endsWith("/events")) return url.origin === base ? route.continue() : route.abort();
  const body = answers[name] ?? (name.endsWith("/history") ? { history: [], source: "mirror", stale: false }
    : name.endsWith("/permissions") ? { pending_prompts: [], approval_mode: "trust_all" } : {});
  return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) });
};
const browser = await chromium.launch({
  ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}),
  args: process.platform === "linux" ? ["--no-sandbox"] : [],
});

try {
  for (const [width, height] of [[390, 844], [820, 1180]]) {
    const context = await browser.newContext({ viewport: { width, height }, colorScheme: "dark", hasTouch: true, isMobile: true });
    await context.addInitScript(() => {
      localStorage.setItem("kollab.setup-guide.v1", JSON.stringify({ step: "done", dismissed: true }));
      localStorage.setItem("kollab.whats-new.v1", JSON.stringify({ seenVersion: "999.999.999" }));
    });
    const page = await context.newPage();
    page.setDefaultTimeout(120_000); // the first page builds the whole app
    await page.route("**/*", answer);
    await page.goto(base, { waitUntil: "commit" });
    await page.getByRole("button", { name: "Toggle Sidebar" }).first().click();
    const row = page.locator("[data-sidebar-agent-row]").filter({ hasText: "Beryl" }).locator("button").first();
    await row.waitFor();
    // The list slides in; a touch needs the row's last place.
    await page.waitForFunction(() => document.getAnimations().every((a) => a.playState !== "running" || a.effect.getComputedTiming().iterations === Infinity));
    const box = await row.boundingBox();
    const [x, y] = [box.x + box.width / 2, box.y + box.height / 2];
    const finger = await context.newCDPSession(page);
    const touch = (type, at) => finger.send("Input.dispatchTouchEvent", { type, touchPoints: type === "touchEnd" ? [] : [{ x: at, y }] });

    await touch("touchStart", x);
    const lifted = page.locator("body > [data-sidebar-agent-row]");
    await lifted.waitFor();
    await touch("touchMove", x + 40);
    await page.screenshot({ path: path.join(output, `row-lifted-${width}.png`) });
    assert.equal(await lifted.evaluate((element) => getComputedStyle(element).listStyleType), "none", `${width} px: the lifted row shows a list dot`);
    await touch("touchMove", x);
    await touch("touchEnd");
    await lifted.waitFor({ state: "detached" });
    console.log(`${width} px: the lifted row of Beryl shows no list dot`);
    await context.close();
  }
} finally {
  await browser.close();
  await vite.close();
}
console.log("issue-3695-lifted-row-dot browser proof: PASS");
