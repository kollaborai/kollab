// Run after `npm run build`: node tests/acceptance/issue-1102-acp-steering.browser.mjs [output folder]
// Switches: the optional output folder saves dark and light screenshots at 390, 820, and 1440px.
// Stages a scripted steering-capable ACP turn in the browser chat stream.
import assert from "node:assert/strict";
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { build } from "vite";
const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_CORE_PATH ?? "playwright-core");
const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
import {
  harnessRequests,
  harnessValue,
  publish,
  row,
  waitForHarnessValue,
} from "./chat-store-browser.mjs";

const outputDir = process.argv[2] ? path.resolve(process.argv[2]) : null;
const screenshotSizes = [
  { width: 390, height: 844 },
  { width: 820, height: 1180 },
  { width: 1440, height: 900 },
];
const turnId = "scripted-acp-turn";
const activeInputId = "scripted-acp-job";
const directMessage = "Keep the migration moving and skip the optional report.";
const queuedMessage =
  "Please preserve the current implementation, verify the request path, and report the result in the running harness turn.";
const longReply = Array.from({ length: 18 }, (_, index) =>
  `Step ${index + 1}: the scripted harness is continuing its long-running task while it accepts direction in the active turn.`,
).join("\n");

async function openChatStoreHarness() {
  const tempRoot = fs.mkdtempSync(path.join(os.tmpdir(), "kollab-1102-proof-"));
  const siteRoot = path.join(tempRoot, "site");
  const fixture = path.join(frontendRoot, "tests/acceptance/live-pending-input.html");
  let server;
  let browser;
  const close = async () => {
    try {
      await browser?.close();
    } finally {
      try {
        if (server?.listening) {
          await new Promise((resolve, reject) => {
            server.close((error) => error ? reject(error) : resolve());
          });
        }
      } finally {
        fs.rmSync(tempRoot, { recursive: true, force: true });
      }
    }
  };
  try {
    await build({
      root: frontendRoot,
      configFile: path.join(frontendRoot, "vite.config.ts"),
      logLevel: "error",
      build: { outDir: siteRoot, emptyOutDir: true, rollupOptions: { input: fixture } },
    });
    const contentTypes = {
      ".css": "text/css; charset=utf-8",
      ".html": "text/html; charset=utf-8",
      ".js": "text/javascript; charset=utf-8",
      ".json": "application/json; charset=utf-8",
      ".svg": "image/svg+xml",
      ".woff2": "font/woff2",
    };
    server = http.createServer((request, response) => {
      const pathname = decodeURIComponent(new URL(request.url ?? "/", "http://localhost").pathname);
      const file = path.resolve(siteRoot, `.${pathname}`);
      const outsideSite = !file.startsWith(`${siteRoot}${path.sep}`) && file !== siteRoot;
      if (outsideSite || !fs.existsSync(file) || fs.statSync(file).isDirectory()) {
        response.writeHead(404).end();
        return;
      }
      response.writeHead(200, { "content-type": contentTypes[path.extname(file)] ?? "application/octet-stream" });
      fs.createReadStream(file).pipe(response);
    });
    await new Promise((resolve, reject) => {
      server.once("error", reject);
      server.listen(0, "127.0.0.1", resolve);
    });
    browser = await chromium.launch({
      headless: true,
      executablePath: process.env.CHROME_PATH ?? chromium.executablePath(),
    });
    const page = await browser.newPage();
    const pageErrors = [];
    page.setDefaultTimeout(120_000);
    page.on("pageerror", (error) => pageErrors.push(error.message));
    await page.goto(`http://127.0.0.1:${server.address().port}/tests/acceptance/live-pending-input.html`, {
      waitUntil: "load",
      timeout: 120_000,
    });
    await page.waitForFunction(() => document.getElementById("connection")?.textContent === "live");
    await page.getByRole("textbox", { name: "Message input" }).waitFor();
    await page.waitForFunction(() => (window.chatHarness?.threadMounts ?? 0) >= 1);
    return { page, pageErrors, close };
  } catch (error) {
    await close();
    throw error;
  }
}

async function checkResponsiveLayout(page, name) {
  for (const theme of ["dark", "light"]) {
    await page.evaluate((mode) => document.documentElement.classList.toggle("dark", mode === "dark"), theme);
    for (const size of screenshotSizes) {
      await page.setViewportSize(size);
      const width = await page.evaluate(() => ({
        client: document.documentElement.clientWidth,
        scroll: document.documentElement.scrollWidth,
      }));
      assert.ok(width.scroll <= width.client, `${name} overflows at ${size.width}px in ${theme} mode`);
      if (outputDir) {
        fs.mkdirSync(outputDir, { recursive: true });
        await page.screenshot({
          path: path.join(outputDir, `issue-1102-acp-${name}-${theme}-${size.width}.png`),
          animations: "disabled",
          fullPage: true,
        });
      }
    }
  }
}

const harness = await openChatStoreHarness();
const { page } = harness;
try {
  // This stream is the browser-side contract for an ACP connector that advertises steering.
  await publish(page, "input.state", { id: activeInputId, state: "started", turn_id: turnId });
  await publish(page, "turn.state", { turn_id: turnId, state: "running", input_ids: [activeInputId] });
  await publish(page, "row.upsert", row({
    id: activeInputId,
    kind: "input",
    role: "user",
    text: "Run the migration and keep the report optional.",
    turnId,
  }));
  await publish(page, "row.upsert", row({
    id: "scripted-acp-reply",
    kind: "reply",
    role: "assistant",
    text: longReply,
    turnId,
    status: "running",
  }));
  await waitForHarnessValue(page, "running", "running");
  await waitForHarnessValue(page, "assistant", longReply);

  const composer = page.getByRole("textbox", { name: "Message input" });
  await composer.fill(directMessage);
  await page.getByRole("button", { name: "Send message while generating" }).click();
  await page.waitForFunction(() => window.chatHarness.requests.some((request) =>
    request.path === "/sessions/s1/inputs" && request.method === "POST"));

  const directRequest = (await harnessRequests(page)).find((request) =>
    request.path === "/sessions/s1/inputs" && request.method === "POST");
  assert.ok(directRequest && typeof directRequest.body === "object" && directRequest.body !== null);
  assert.equal(directRequest.body.text, directMessage);
  const directInputId = directRequest.body.id;
  assert.match(directInputId, /^web-[0-9a-f]{24}$/);

  // The scripted steering-capable ACP reports that this input joined the active turn.
  await publish(page, "input.state", { id: directInputId, state: "joined", turn_id: turnId });
  await publish(page, "turn.state", {
    turn_id: turnId,
    state: "running",
    input_ids: [activeInputId, directInputId],
  });
  await publish(page, "row.upsert", row({
    id: directInputId,
    kind: "input",
    role: "user",
    text: directMessage,
    turnId,
  }));
  await page.locator(`[data-chat-row-id="${directInputId}"]`).waitFor();
  await page.waitForFunction((id) => {
    const inputs = JSON.parse(document.getElementById("input-states")?.textContent ?? "{}");
    return inputs[id]?.state === "joined" && inputs[id]?.turn_id === "scripted-acp-turn";
  }, directInputId);
  assert.equal(await harnessValue(page, "running"), "running", "steering must leave the active turn running");
  assert.equal((await harnessValue(page, "ids")).split("|").filter((id) => id === directInputId).length, 1,
    "the steered input must have one visible row");
  assert.equal((await harnessRequests(page)).filter((request) => request.path.endsWith("/send-now")).length, 0,
    "an ordinary message must use default steering without a second send-now request");

  await publish(page, "input.state", { id: "scripted-queued-input", state: "queued", turn_id: null });
  await publish(page, "row.upsert", row({
    id: "scripted-queued-input",
    kind: "input",
    role: "user",
    text: queuedMessage,
  }));
  const queuedList = page.getByRole("list", { name: "Queued messages" });
  await queuedList.getByText(queuedMessage, { exact: true }).waitFor();
  await page.getByRole("button", { name: "Send 1 queued message now" }).waitFor();
  await checkResponsiveLayout(page, "running-queued");

  await page.getByRole("button", { name: "Send 1 queued message now" }).click();
  await page.waitForFunction(() => window.chatHarness.requests.some((request) =>
    request.path === "/sessions/s1/inputs/scripted-queued-input/send-now" && request.method === "POST"));
  await publish(page, "input.state", { id: "scripted-queued-input", state: "joined", turn_id: turnId });
  await publish(page, "turn.state", {
    turn_id: turnId,
    state: "running",
    input_ids: [activeInputId, directInputId, "scripted-queued-input"],
  });
  await publish(page, "row.upsert", row({
    id: "scripted-queued-input",
    kind: "input",
    role: "user",
    text: queuedMessage,
    turnId,
  }));
  await page.locator('[data-slot="web-queue-panel"]').waitFor({ state: "detached" });
  assert.equal((await harnessValue(page, "ids")).split("|").filter((id) => id === "scripted-queued-input").length, 1,
    "Send Now must move the queued input into the active turn once");
  assert.equal(await harnessValue(page, "running"), "running");
  assert.deepEqual(harness.pageErrors, []);
  console.log("PASS: a scripted steering-capable ACP turn receives direct and Send Now messages without duplicate rows.");
} finally {
  await harness.close();
}
