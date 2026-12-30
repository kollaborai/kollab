// Run after npm run build: node tests/acceptance/worker-csp-3313.browser.mjs [screenshot directory]
// Serves the production files through browser interception with the server's CSP; the server test checks the actual header.
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import fs from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { launchAcceptanceBrowser, makeFixtures, openPage, until } from "../learn-browser-acceptance.mjs";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../dist");
const baseUrl = "http://kollab.test";
const index = await fs.readFile(path.join(root, "index.html"));
const match = index.toString().match(/<script\s+type="importmap"[^>]*>([\s\S]*?)<\/script>/);
assert.ok(match, "the production page has an import map");
const digest = createHash("sha256").update(match[1]).digest("base64");
const policy = `script-src 'self' 'sha256-${digest}'; worker-src 'self' blob:`;
const session = { session_id: "worker-test", name: "Worker test", agent: "coder", identity: "local-coder", profile: "default", workspace: "/workspace", external: false };
const history = [{ role: "assistant", content: "Open `app.ts`.", thinking: null, timestamp: "2026-12-23T19:20:00.000000", metadata: {} }];
const browser = await launchAcceptanceBrowser();
try {
  const { context, page, pageErrors, consoleErrors } = await openPage(browser, baseUrl, makeFixtures({ sessions: [session], history }));
  const violations = [];
  const workers = [];
  page.on("worker", (worker) => workers.push(worker.url()));
  await page.exposeFunction("recordPolicyViolation", (directive) => violations.push(directive));
  await page.addInitScript(() => document.addEventListener("securitypolicyviolation", (event) => window.recordPolicyViolation(event.effectiveDirective)));
  await page.route(/\/sessions\/worker-test\/code\//, async (route) => {
    const url = new URL(route.request().url());
    const ok = (data) => route.fulfill({ json: { success: true, data } });
    if (url.pathname.endsWith("/fs/resolve")) return ok({ root: "/workspace", files: { "app.ts": "/workspace/app.ts" } });
    if (url.pathname.endsWith("/folders")) return ok({ default: "/workspace", folders: [{ path: "/workspace", branch: "main" }] });
    if (url.pathname.endsWith("/fs/file")) return ok({ path: "/workspace/app.ts", content: "export const answer: number = 42;\n", version: "1", mtime: 1 });
    if (url.pathname.endsWith("/fs/tree")) return ok({ path: "/workspace", tree: [{ name: "app.ts", path: "/workspace/app.ts", type: "file", ext: "ts" }] });
    return ok({ status: {} });
  });
  await page.route((url) => url.origin === baseUrl && (url.pathname === "/" || url.pathname.startsWith("/assets/")), async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === "/") return route.fulfill({ body: index, contentType: "text/html", headers: { "Content-Security-Policy": policy } });
    const file = path.join(root, url.pathname);
    const ext = path.extname(file);
    const types = { ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".woff2": "font/woff2" };
    return route.fulfill({ body: await fs.readFile(file), contentType: types[ext] ?? "application/octet-stream" });
  });
  await page.goto(`${baseUrl}/`, { waitUntil: "domcontentloaded" });
  await page.getByRole("link", { name: "app.ts", exact: true }).click();
  await page.locator(".monaco-editor .view-line", { hasText: "answer" }).waitFor();
  await until(() => workers.some((url) => url.startsWith("blob:")), "Monaco worker did not start", 30000);
  await until(() => page.locator(".monaco-editor .view-line").count(), "editor did not render", 30000);
  if (process.argv[2]) {
    await fs.mkdir(process.argv[2], { recursive: true });
    await page.screenshot({ path: path.join(process.argv[2], "worker-csp-3313.png") });
  }
  assert.deepEqual(violations, []);
  assert.deepEqual(pageErrors, []);
  assert.deepEqual(consoleErrors.filter((message) => /worker|content security policy/i.test(message)), []);
  await context.close();
  console.log("PASS: Monaco blob worker starts without CSP violations or page errors");
} finally {
  await browser.close();
}
