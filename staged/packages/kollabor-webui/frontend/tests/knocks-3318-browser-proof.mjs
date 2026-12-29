// Run from the frontend folder with: node tests/knocks-3318-browser-proof.mjs <output-folder>
// Saves the phone refusal and agent confirmation, with the surrounding flow.
// The browser uses a local API fixture for a ringing peer, its acceptance, and the agent permission action.
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";
import { createServer } from "vite";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const output = path.resolve(process.argv[2] ?? "dist/knocks-3318-proof");
const sessionId = "knocks-proof-session";
const contactKey = "cd".repeat(32);
const contactRoute = "0011223344556677";
const device = "friend-laptop";
let accepted = false;
let allowed = false;
let refuse = true;
const refusal = "A device named friend-laptop-work is already on this network; it must pick another name and knock again";

function panelData() {
  return {
    address: "kollabor.ai/c/abcdef0123456789",
    domain: "kollabor.ai",
    mode: "everyone",
    online: true,
    ringing: accepted ? [] : [{ id: "ring-1", device, text: "Could you help me plan the next release?", left: 271 }],
    calls: [],
    missed: [],
    expected: [],
    blocked: [],
    contacts: accepted
      ? [{ key: contactKey, device, route: contactRoute, agents: [{ name: "lapis", allowed, online: true }] }]
      : [],
  };
}

const vite = await createServer({
  root,
  configFile: path.join(root, "vite.config.ts"),
  logLevel: "error",
  server: { host: "127.0.0.1", port: 0, strictPort: false, hmr: false },
});
let browser;

try {
  await vite.listen();
  const address = vite.httpServer.address();
  assert.ok(address && typeof address !== "string", "Vite did not expose its local port");
  const origin = `http://127.0.0.1:${address.port}`;
  browser = await chromium.launch({
    headless: true,
    ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}),
    args: ["--no-sandbox"],
  });
  await mkdir(output, { recursive: true });

  for (const theme of ["light"]) {
    for (const width of [390]) {
      accepted = false;
      allowed = false;
      const height = width === 390 ? 844 : 900;
      const page = await browser.newPage({ viewport: { width, height } });
      const actions = [];
      const pageErrors = [];
      page.on("pageerror", (error) => pageErrors.push(error.message));
      await page.route("**/*", async (route) => {
        const url = new URL(route.request().url());
        if (url.origin !== origin) return route.abort();
        const pathname = url.pathname.replace(/^\/api(?=\/)/, "");
        if (pathname === `/sessions/${sessionId}/panels/connect-knocks` && route.request().method() === "GET") {
          return route.fulfill({ status: 200, json: { knocks: panelData() } });
        }
        if (pathname.startsWith(`/sessions/${sessionId}/panels/connect-knocks/actions/`)) {
          const action = pathname.split("/").at(-1);
          const payload = route.request().postDataJSON();
          actions.push({ action, payload });
          if (action === "accept" && refuse) return route.fulfill({ status: 200, json: { ok: false, message: refusal, panel: { knocks: panelData() } } });
          if (action === "accept") accepted = true;
          if (action === "allow") {
            assert.equal(payload.id, `allow:${contactKey}:lapis`);
            allowed = true;
          }
          return route.fulfill({ status: 200, json: { ok: true, message: action === "allow" ? "Agent allowed." : "", panel: { knocks: panelData() } } });
        }
        if (pathname === `/sessions/${sessionId}/context`) {
          return route.fulfill({ status: 200, json: { status: "unavailable", source: "daemon", used: null, window: null } });
        }
        const viteAsset =
          pathname === "/" ||
          pathname.startsWith("/@") ||
          pathname.startsWith("/src/") ||
          pathname.startsWith("/tests/") ||
          pathname.startsWith("/node_modules/") ||
          pathname.startsWith("/assets/");
        if (viteAsset) return route.continue();
        return route.fulfill({ status: 200, json: {} });
      });

      await page.goto(`${origin}/tests/knocks-3075.fixture.html`, { waitUntil: "domcontentloaded" });
      await page.evaluate((dark) => document.documentElement.classList.toggle("dark", dark), theme === "dark");
      const notice = page.locator('[data-slot="knock-notice"]');
      await notice.getByText(`${device} is knocking.`).waitFor();
      await page.screenshot({ path: path.join(output, `knocks-3075-notice-${theme}-${width}.png`), fullPage: true, animations: "disabled" });

      await notice.getByRole("button", { name: "View", exact: true }).click();
      await page.getByText("Step 1 of 2 · Add this device?", { exact: true }).waitFor();
      await page.screenshot({ path: path.join(output, `knocks-3075-ring-step-1-${theme}-${width}.png`), fullPage: true, animations: "disabled" });

      await page.getByRole("button", { name: "Accept", exact: true }).click();
      const error = page.getByText(refusal, { exact: true });
      await error.waitFor();
      assert.equal(await error.getAttribute("role"), "alert");
      assert.ok((await error.getAttribute("class")).includes("text-destructive"));
      const errorBox = await error.boundingBox();
      assert.ok(errorBox && errorBox.y >= 0 && errorBox.y + errorBox.height <= height, "Accept refusal must be visible within the phone viewport");
      await page.screenshot({ path: path.join(output, "knocks-3318-refusal.png"), animations: "disabled" });
      refuse = false;
      await page.getByRole("button", { name: "Accept", exact: true }).click();
      await page.getByText(`Step 2 of 2 · Which of your agents may ${device} message?`, { exact: true }).waitFor();
      const permission = page.getByRole("switch", { name: `Let ${device} message lapis` });
      assert.equal(await permission.getAttribute("aria-checked"), "false", "accepting a knock must leave agent messaging unallowed");
      await page.screenshot({ path: path.join(output, `knocks-3075-ring-step-2-${theme}-${width}.png`), fullPage: true, animations: "disabled" });

      await permission.click();
      await page.waitForFunction(() => document.querySelector('[role="switch"]')?.getAttribute("aria-checked") === "true");
      const confirmation = page.getByText("Agent allowed.", { exact: true });
      await confirmation.waitFor();
      assert.equal(await confirmation.getAttribute("role"), "status");
      const confirmationBox = await confirmation.boundingBox();
      assert.ok(confirmationBox && confirmationBox.y >= 0 && confirmationBox.y + confirmationBox.height <= height, "Agent confirmation must be visible within the phone viewport");
      await page.screenshot({ path: path.join(output, "knocks-3318-confirmation.png"), animations: "disabled" });
      assert.deepEqual(actions.map(({ action }) => action), ["accept", "accept", "allow"]);
      assert.equal(actions[2].payload.id, `allow:${contactKey}:lapis`);
      await page.screenshot({ path: path.join(output, `knocks-3075-agent-allowed-${theme}-${width}.png`), fullPage: true, animations: "disabled" });
      assert.deepEqual(pageErrors, [], `browser errors at ${width}px in ${theme} theme`);
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `horizontal overflow at ${width}px in ${theme} theme`);
      await page.close();
    }
  }
  console.log("PASS: phone refusal and agent confirmation are visible and distinguished");
  console.log(`SCREENSHOTS: ${output}`);
} finally {
  await browser?.close();
  await vite.close();
}
