// Usage: node tests/editor-line-3690.browser-proof.mjs [screenshot folder]
// Opens two chat file links in one real editor session and captures the second file at line 70.
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { preview } from "vite";
import { launchAcceptanceBrowser, makeFixtures, openPage, until } from "./learn-browser-acceptance.mjs";

const outputDir = process.argv[2] ? path.resolve(process.argv[2]) : null;
const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const workspace = "/editor-line-demo";
const files = {
  "src/checkout/totals.ts": Array.from({ length: 80 }, (_, index) => `export const checkoutLine${index + 1} = ${index + 1};`).join("\n"),
  "src/cart.ts": Array.from({ length: 80 }, (_, index) => `export const cartLine${index + 1} = ${index + 1};`).join("\n"),
};
const message = "I found `src/checkout/totals.ts:42` and `src/cart.ts:70`.";
const session = {
  session_id: "editor-line-demo", name: "Editor line demo", agent: "coder", identity: "local-coder", profile: "default",
  workspace, external: false,
};
const row = (role, content) => ({ role, content, thinking: null, timestamp: "2026-12-23T19:20:00.000000", metadata: {} });
const link = (page, name) => page.getByRole("link", { name, exact: true });

async function waitForLine(page, line, text) {
  await page.locator(".monaco-editor .view-line", { hasText: text }).waitFor({ timeout: 30_000 });
  await until(
    () => page.locator(".monaco-editor .active-line-number").allInnerTexts().then((lines) => lines.includes(String(line))),
    `the editor cursor is not on line ${line}`,
    30_000,
  );
}

try {
  await fs.access(path.join(frontendRoot, "dist", "index.html"));
} catch {
  throw new Error("Built frontend is missing; run npm run build before this proof.");
}

const server = await preview({
  root: frontendRoot,
  configFile: path.join(frontendRoot, "vite.config.ts"),
  preview: { host: "127.0.0.1", port: 0, strictPort: false },
});
const address = server.httpServer.address();
if (!address || typeof address === "string") {
  await new Promise((resolve, reject) => server.httpServer.close((error) => (error ? reject(error) : resolve())));
  throw new Error("Vite preview did not expose a local listener.");
}

const baseUrl = `http://127.0.0.1:${address.port}`;
let browser;
try {
  browser = await launchAcceptanceBrowser();
  const fixtures = makeFixtures({
    sessions: [session],
    history: [row("user", "Open the checkout files."), row("assistant", message)],
  });
  const { context, page, pageErrors } = await openPage(browser, baseUrl, fixtures, { viewport: { width: 1280, height: 900 } });
  await page.route(/\/sessions\/editor-line-demo\/code\//, async (route) => {
    const url = new URL(route.request().url());
    const ok = (data) => route.fulfill({ json: { success: true, data } });
    if (url.pathname.endsWith("/fs/resolve")) {
      const { names } = route.request().postDataJSON();
      return ok({ root: workspace, files: Object.fromEntries(names.filter((name) => files[name]).map((name) => [name, `${workspace}/${name}`])) });
    }
    if (url.pathname.endsWith("/folders")) return ok({ default: workspace, folders: [{ path: workspace, branch: "main" }] });
    if (url.pathname.endsWith("/fs/file")) {
      const name = url.searchParams.get("path").slice(workspace.length + 1);
      if (!files[name]) {
        return route.fulfill({ status: 404, json: { success: false, error: { code: "not_found", message: "File not found." } } });
      }
      return ok({ path: `${workspace}/${name}`, content: files[name], version: "1", mtime: 1 });
    }
    if (url.pathname.endsWith("/fs/list")) return ok({ path: workspace, parent: "/", entries: [], next: null });
    if (url.pathname.endsWith("/fs/tree")) return ok({ path: workspace, tree: [] });
    return ok({ status: {} });
  });

  await page.goto(`${baseUrl}/`, { waitUntil: "domcontentloaded", timeout: 120_000 });
  await link(page, "src/checkout/totals.ts:42").waitFor({ timeout: 120_000 });
  await link(page, "src/checkout/totals.ts:42").click();
  await page.locator(".monaco-editor .view-line").first().waitFor({ timeout: 120_000 });

  await page.getByRole("button", { name: "Chat", exact: true }).click();
  await link(page, "src/cart.ts:70").waitFor({ timeout: 120_000 });
  await link(page, "src/cart.ts:70").click();
  await waitForLine(page, 70, "cartLine70 = 70");
  assert.equal(context.pages().length, 1, "opening the second file stays in the chat tab");

  let screenshotPath = null;
  if (outputDir) {
    await fs.mkdir(outputDir, { recursive: true });
    screenshotPath = path.join(outputDir, "editor-line-3690-second-file-line-70.png");
    await page.screenshot({ path: screenshotPath, animations: "disabled" });
  }
  assert.deepEqual(pageErrors, []);
  console.log(`PASS: the second chat file opens at line 70.${screenshotPath ? ` Screenshot: ${screenshotPath}` : ""}`);
  await context.close();
} finally {
  await browser?.close();
  await new Promise((resolve, reject) => server.httpServer.close((error) => (error ? reject(error) : resolve())));
}
