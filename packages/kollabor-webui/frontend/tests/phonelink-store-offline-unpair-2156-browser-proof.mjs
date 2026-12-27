// Run after `npm run build:store` with:
//   node tests/phonelink-store-offline-unpair-2156-browser-proof.mjs <screenshot-directory>
// CHROME_PATH optionally selects a Chromium executable.
// Starts the generated store app through its real mobile entry with a paired computer that
// never answers, then checks offline unpair and reconnect behavior (#2156, #3684) without the app mounting (#2147).
import assert from "node:assert/strict";
import { access, mkdir, readFile } from "node:fs/promises";
import { createServer } from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { chromium } from "playwright-core";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(frontendRoot, "../../..");
const mobileRoot = path.join(repoRoot, "desktop/mobile");
const screenshotDir = path.resolve(
  process.argv[2] ?? path.join(frontendRoot, "dist/phonelink-store-offline-unpair-2156-proof"),
);
const IDENTITY = "kollab.phonelink.identity.v1";
const OFFLINE_COPY =
  "Your computer is offline. This phone's saved data is erased now, but the computer keeps this phone in its list until you remove it there (Settings > PhoneLink).";

for (const asset of ["loader.js", "dist/phonelink/app/phone-app.js"]) {
  await access(path.join(mobileRoot, asset));
}

const contentTypes = new Map([
  [".css", "text/css; charset=utf-8"],
  [".html", "text/html; charset=utf-8"],
  [".js", "text/javascript; charset=utf-8"],
  [".json", "application/json; charset=utf-8"],
  [".png", "image/png"],
  [".svg", "image/svg+xml"],
  [".webmanifest", "application/manifest+json; charset=utf-8"],
  [".webp", "image/webp"],
  [".woff", "font/woff"],
  [".woff2", "font/woff2"],
]);
const server = createServer(async (request, response) => {
  if (request.method !== "GET" && request.method !== "HEAD") {
    response.writeHead(405).end();
    return;
  }
  let pathname;
  try {
    pathname = decodeURIComponent(new URL(request.url ?? "/", "http://127.0.0.1").pathname);
  } catch {
    response.writeHead(400).end();
    return;
  }
  const file = path.resolve(mobileRoot, `.${pathname === "/" ? "/index.html" : pathname}`);
  if (file !== mobileRoot && !file.startsWith(`${mobileRoot}${path.sep}`)) {
    response.writeHead(403).end();
    return;
  }
  try {
    const body = await readFile(file);
    response.writeHead(200, {
      "Content-Length": String(body.byteLength),
      "Content-Type": contentTypes.get(path.extname(file)) ?? "application/octet-stream",
    });
    response.end(request.method === "HEAD" ? undefined : body);
  } catch {
    response.writeHead(404).end();
  }
});
let browser;
let relayConnectionCount = 0;
const relayConnectionWaiters = new Set();

function waitForRelayConnectionAfter(previousCount) {
  return new Promise((resolve, reject) => {
    const waiter = (count) => {
      if (count <= previousCount) return;
      clearTimeout(timeout);
      relayConnectionWaiters.delete(waiter);
      resolve(count);
    };
    const timeout = setTimeout(() => {
      relayConnectionWaiters.delete(waiter);
      reject(new Error("The phone did not retry its relay connection"));
    }, 15000);
    relayConnectionWaiters.add(waiter);
  });
}

try {
  await mkdir(screenshotDir, { recursive: true });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const address = server.address();
  assert.ok(address && typeof address !== "string", "Static server did not bind a local port");
  browser = await chromium.launch({
    ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}),
    args: process.platform === "linux" ? ["--no-sandbox"] : [],
  });
  const context = await browser.newContext({
    viewport: { width: 390, height: 844 },
    colorScheme: "dark",
    hasTouch: true,
  });
  // Seed the paired computer once: the erase reloads the page and must not get it back.
  await context.addInitScript((identityKey) => {
    if (window.name === "seeded") return; // outlives the reload, and is not in the storage that the erase clears
    localStorage.setItem("kollab.phone.directory", "https://computer.test/relay/v1/phone/");
    localStorage.setItem(identityKey, JSON.stringify({
      id: "1".repeat(32),
      room: "2".repeat(64),
      host: "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a",
      seed: "4".repeat(64),
      expires: 4102444800,
      approved: true,
    }));
    window.name = "seeded";
  }, IDENTITY);
  const page = await context.newPage();
  const pageErrors = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  await page.routeWebSocket(/.*/, (socket) => {
    socket.close();
    relayConnectionCount += 1;
    for (const waiter of relayConnectionWaiters) waiter(relayConnectionCount);
  });
  await page.goto(`http://127.0.0.1:${address.port}/index.html`, { waitUntil: "load" });

  const shell = page.locator("#kollab-phone-shell");
  await page.waitForFunction(
    () => document.querySelector("#kollab-phone-shell")?.innerText.includes("Your computer is offline."),
    null,
    { timeout: 30000 },
  );
  assert.ok(relayConnectionCount > 0, "the paired phone never opened its relay connection");
  const unpair = shell.getByRole("button", { name: "Unpair This Phone" });
  await unpair.waitFor({ state: "visible" });
  await page.screenshot({ path: path.join(screenshotDir, "2156-offline-screen-390.png"), animations: "disabled" });
  assert.equal(await page.locator("#root").evaluate((root) => root.childElementCount), 0, "offline launch mounted the app");

  // Cancel goes back to the offline screen and keeps the link.
  await unpair.click();
  await shell.getByText(OFFLINE_COPY, { exact: true }).waitFor();
  await shell.getByRole("button", { name: "Cancel" }).click();
  await shell.getByText("Your computer is offline.", { exact: false }).first().waitFor();
  assert.ok(await page.evaluate((key) => localStorage.getItem(key), IDENTITY), "Cancel erased the link");

  // Keep the question open while the real store loader makes another relay connection.
  await shell.getByRole("button", { name: "Unpair This Phone" }).click();
  const question = shell.getByRole("heading", { name: "Unpair This Phone?" });
  await question.waitFor({ state: "visible" });
  await waitForRelayConnectionAfter(relayConnectionCount);
  assert.equal(await question.count(), 1, "a relay reconnect closed the offline unpair question");
  await page.screenshot({
    path: path.join(screenshotDir, "3684-offline-unpair-question-after-retry-390.png"),
    animations: "disabled",
  });
  await shell.getByRole("button", { name: "Cancel" }).click();
  await shell.getByText("Your computer is offline.", { exact: false }).first().waitFor();
  assert.ok(await page.evaluate((key) => localStorage.getItem(key), IDENTITY), "Cancel erased the link after retry");

  await shell.getByRole("button", { name: "Unpair This Phone" }).click();
  await shell.getByText(OFFLINE_COPY, { exact: true }).waitFor();
  await page.screenshot({ path: path.join(screenshotDir, "2156-offline-confirm-390.png"), animations: "disabled" });
  await Promise.all([
    page.waitForEvent("load", { timeout: 30000 }),
    shell.getByRole("button", { name: "Unpair This Phone" }).click(),
  ]);
  assert.deepEqual(await page.evaluate(() => Object.keys(localStorage)), [], "unpair left saved data on the phone (#3380)");
  assert.equal(await page.locator("#root").evaluate((root) => root.childElementCount), 0, "unpair mounted the app");
  // A phone without a link starts at the start screen (#3361).
  await page.getByRole("button", { name: "Try the Demo" }).waitFor();
  await page.getByRole("button", { name: "Pair a Computer" }).waitFor();
  await page.screenshot({ path: path.join(screenshotDir, "2156-offline-after-unpair-390.png"), animations: "disabled" });
  assert.deepEqual(pageErrors, [], "store app raised a page error");
  console.log("PASS offline store app unpaired from its offline screen without mounting the app.");
} finally {
  await browser?.close();
  await new Promise((resolve, reject) =>
    server.close((error) => (error ? reject(error) : resolve())),
  );
}
