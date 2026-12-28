// Run from the frontend: node tests/issue-3549-dialog-scroll-browser-proof.mjs <output-folder>
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { mkdir } from "node:fs/promises";
import path from "node:path";
import { createServer } from "vite";
const require = createRequire(import.meta.url);
const { chromium } = require("playwright-core");
const output = process.argv[2];
const definitions = Object.fromEntries(["alpha", "beta", "gamma", "delta"].map((name) => [name, { type: "stdio", command: "server", description: "A server", enabled: true }]));
const server = await createServer({ configFile: "vite.config.ts", logLevel: "error", server: { host: "127.0.0.1", port: 0, hmr: false } });
let browser;
try {
  await server.listen();
  const origin = `http://127.0.0.1:${server.httpServer.address().port}`;
  browser = await chromium.launch({ headless: true, ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}), args: ["--no-sandbox"] });
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  let saved;
  await page.route("**/*", async (route) => {
    const url = new URL(route.request().url());
    if (url.origin !== origin) return route.abort();
    const pathname = url.pathname.replace(/^\/api(?=\/)/, "");
    if (pathname === "/mcp/servers/alpha" && route.request().method() === "PUT") {
      saved = route.request().postDataJSON();
      definitions.alpha = saved;
      return route.fulfill({ json: saved });
    }
    if (pathname === "/mcp/servers") return route.fulfill({ json: { servers: definitions } });
    if (pathname.startsWith("/sessions/")) return route.fulfill({ json: { session_id: "session-a", servers: {} } });
    if (pathname === "/config") return route.fulfill({ json: {} });
    if (pathname === "/hub/agents") return route.fulfill({ json: { agents: [] } });
    return route.continue();
  });
  await page.goto(`${origin}/tests/acceptance/session-mcp.html`);
  await page.getByRole("button", { name: "MCP Servers" }).click();
  const dialog = page.getByRole("dialog", { name: "MCP Servers" });
  await page.setViewportSize({ width: 390, height: 844 });
  await dialog.getByRole("button", { name: "Edit alpha" }).click();
  await dialog.getByLabel("Server description").fill("Changed on phone");
  const overflow = await dialog.evaluate((el) => ({ style: getComputedStyle(el).overflowY, scroll: el.scrollHeight > el.clientHeight }));
  assert.equal(overflow.style, "auto", "the overflowing dialog must allow vertical scrolling");
  assert.equal(overflow.scroll, true, "four servers and the edit form exceed the phone viewport");
  const save = dialog.getByRole("button", { name: "Save Server" });
  await save.scrollIntoViewIfNeeded();
  const rect = await save.boundingBox();
  assert.ok(rect.y >= 0 && rect.y + rect.height <= 844, "Save Server is within the viewport");
  if (output) {
    await mkdir(output, { recursive: true });
    await page.screenshot({ path: path.join(output, "issue-3549-mcp-phone.png") });
  }
  await save.click();
  await dialog.getByText("Edit alpha", { exact: true }).waitFor({ state: "hidden" });
  assert.equal(saved.description, "Changed on phone");
  console.log("Phone MCP dialog scroll and save passed.");
} finally {
  await browser?.close();
  await server.close();
}
