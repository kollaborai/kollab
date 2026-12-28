// Run from the frontend folder with: node tests/knock-list-3071-browser-proof.mjs <output-folder>
// One walk through #3071, #3073 and #3074 on the Knocks card: Let In Once on a ringing knock, the list with a guest,
// a message that waits and the Recent rows, then a contact changed from Ask Me to Always Allow. Saves each state at
// 390, 820 and 1280px in both themes. The API is a local fixture; the page is the one #3075's proof uses.
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";
import { createServer } from "vite";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const output = path.resolve(process.argv[2] ?? "dist/knock-list-3071-proof");
const sessionId = "knocks-proof-session";
const key = "cd".repeat(32);
const whole = `Friday's release needs one more check. ${"The build passed on our side, and the notes are ready for you to read. ".repeat(6)}Can lapis run the smoke test and send me the result?`;
let state;

function panelData() {
  const at = Math.floor(Date.now() / 1000);
  const contact = (over) => ({
    trust: "agents", held: [], waiting: 0,
    agents: [{ name: "lapis", allowed: true, online: true }, { name: "ruby", allowed: false, online: true }],
    ...over,
  });
  const held = state.answered ? [] : [{ id: "m1", agent: "lapis", text: whole.slice(0, 280), at: at - 40, left: 512 }];
  return {
    address: "kollabor.ai/c/abcdef0123456789",
    domain: "kollabor.ai",
    mode: "everyone",
    online: true,
    agent: "lapis",
    network_manual: false,
    ringing: state.guest ? [] : [{ id: "ring-1", device: "friend-laptop", text: "Could you help me plan the next release?", left: 271 }],
    guests: state.guest ? [{ route: "8899aabbccddeeff", device: "friend-laptop", agent: "lapis", left: 3540 }] : [],
    calls: [], missed: [], expected: [], blocked: [],
    contacts: [
      contact({ key, device: "home-mac", route: "0011223344556677", trust: state.trust, held, waiting: held.length }),
      contact({ key: "ef".repeat(32), device: "studio-pc", route: "1122334455667788" }),
    ],
    recent: [
      { id: "m1", key, device: "home-mac", agent: "lapis", text: whole.slice(0, 280), at: at - 40, outcome: state.answered ? "delivered" : "held" },
      { id: "m2", key: "ef".repeat(32), device: "studio-pc", agent: "ruby", text: "Is the staging key still valid?", at: at - 5400, outcome: "refused" },
      { id: "m3", key: "ef".repeat(32), device: "studio-pc", agent: "lapis", text: "Thanks, the notes look right.", at: at - 9000, outcome: "delivered" },
    ],
    recent_error: false,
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

  // The window is tall instead of a full-page shot: that shot resizes the window to 1px for a moment, which swaps the
  // desktop panel for the phone sheet and closes the card.
  for (const theme of ["light", "dark"]) {
    for (const width of [390, 820, 1280]) {
      state = { guest: false, answered: false, trust: "ask" };
      const context = await browser.newContext({ viewport: { width, height: 1600 }, hasTouch: width === 390, isMobile: width === 390 });
      const page = await context.newPage();
      page.setDefaultTimeout(120_000);
      const actions = [];
      const pageErrors = [];
      page.on("pageerror", (error) => pageErrors.push(error.message));
      await page.route("**/*", async (route) => {
        const url = new URL(route.request().url());
        if (url.origin !== origin) return route.abort();
        const pathname = url.pathname.replace(/^\/api(?=\/)/, "");
        if (pathname === `/sessions/${sessionId}/panels/connect-knocks` && route.request().method() === "GET")
          return route.fulfill({ status: 200, json: { knocks: panelData() } });
        if (pathname.startsWith(`/sessions/${sessionId}/panels/connect-knocks/actions/`)) {
          const action = pathname.split("/").at(-1);
          const payload = route.request().postDataJSON();
          if (action === "message") return route.fulfill({ status: 200, json: { ok: true, message: whole } });
          actions.push({ action, payload });
          if (action === "accept_once") state.guest = true;
          if (action === "accept_message") state.answered = true;
          if (action === "trust") state.trust = payload.level;
          const message = { accept_once: "Friend-laptop can message lapis for one hour; it is not added to your Knock List.", accept_message: "Sent home-mac's message to lapis.", trust: "Home-mac is set to Always Allow." }[action];
          return route.fulfill({ status: 200, json: { ok: true, message, panel: { knocks: panelData() } } });
        }
        if (pathname === `/sessions/${sessionId}/context`)
          return route.fulfill({ status: 200, json: { status: "unavailable", source: "daemon", used: null, window: null } });
        if (pathname === "/" || /^\/(@|src\/|tests\/|node_modules\/|assets\/)/.test(pathname)) return route.continue();
        return route.fulfill({ status: 200, json: {} });
      });
      const shot = (name) => page.screenshot({ path: path.join(output, `knock-list-${name}-${theme}-${width}.png`), animations: "disabled" });
      // The sheet and the panel cut off what runs past their edge, so the page never scrolls sideways: look at each control.
      const fits = async (where) => {
        const cut = await page.evaluate(() => {
          const card = document.getElementById("session-knocks-card");
          const edge = card.getBoundingClientRect().right;
          const past = [...card.querySelectorAll("button, input, label")].filter((item) => item.getBoundingClientRect().right > edge + 1);
          const short = [...card.querySelectorAll(".truncate")].filter((item) => item.scrollWidth > item.clientWidth);
          return [...past, ...short].map((item) => item.textContent || item.getAttribute("aria-label"));
        });
        assert.deepEqual(cut, [], `${where}: cut off at ${width}px in ${theme} theme`);
      };

      await page.goto(`${origin}/tests/knocks-3075.fixture.html`, { waitUntil: "load" });
      await page.evaluate((dark) => document.documentElement.classList.toggle("dark", dark), theme === "dark");
      await page.locator('[data-slot="knock-notice"]').getByRole("button", { name: "View", exact: true }).click();
      const once = page.getByRole("button", { name: "Let In Once", exact: true });
      await once.waitFor();
      await page.getByText("Let In Once lets it message lapis for one hour without adding it.").waitFor();
      await shot("let-in-once");
      await fits("ringing knock");

      await once.click();
      await page.getByText("In For An Hour", { exact: true }).waitFor();
      await page.getByText("lapis · 59 min left", { exact: true }).waitFor();
      await page.locator("[data-full-text$='send me the result?']").first().waitFor(); // read whole before the owner answers
      await page.getByText("Waiting for you", { exact: true }).waitFor();
      await shot("list");
      await fits("list");

      await page.getByRole("button", { name: /^home-mac\s*Asks you first/ }).click();
      assert.equal(await page.getByRole("radio", { name: /^Ask Me/ }).isChecked(), true);
      await shot("ask-me");
      await fits("contact");

      await page.getByRole("button", { name: "Accept", exact: true }).click();
      await page.getByRole("radio", { name: /^Always Allow/ }).click();
      await page.waitForFunction(() => !document.querySelector('[aria-label="Let home-mac message lapis"]'));
      await shot("always-allow");
      await fits("contact after a change");

      assert.deepEqual(actions, [
        { action: "accept_once", payload: { id: "ringing:ring-1", agent: "lapis" } },
        { action: "accept_message", payload: { id: "m1" } },
        { action: "trust", payload: { key, level: "open" } },
      ]);
      assert.deepEqual(pageErrors, [], `browser errors at ${width}px in ${theme} theme`);
      await context.close();
    }
  }
  console.log("PASS: Let In Once, a held message, contact trust and Recent work at 390, 820 and 1280px in light and dark themes");
  console.log(`SCREENSHOTS: ${output}`);
} finally {
  await browser?.close();
  await vite.close();
}
