// #3304: a file an agent names in chat opens in the Code Editor, at its line, in the real app with the real editor.
// Run after `npm ci`: npm run test:e2e:chat-file-links [-- <screenshot folder>]
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { preview } from "vite";
import { launchAcceptanceBrowser, makeFixtures, openPage, until } from "../learn-browser-acceptance.mjs";

const outputDir = process.argv[2] ? path.resolve(process.argv[2]) : null;
const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const WS = "/demo-shop";
const FILES = {
  "docs/launch-plan.md": "# Launch plan\n\nShip the shop.\n",
  "src/checkout/totals.ts": Array.from({ length: 80 }, (_, i) => `export const line${i + 1} = ${i + 1};`).join("\n"),
};
const MESSAGE = [
  "The plan is in `docs/launch-plan.md` and the bug is at `src/checkout/totals.ts:42`.",
  "",
  "I have not written `docs/release-notes.md` yet. Details are in [the plan](docs/launch-plan.md).",
].join("\n");
const SESSION = {
  session_id: "files-demo", name: "Files demo", agent: "coder", identity: "local-coder", profile: "default",
  workspace: WS, external: false,
};
const row = (role, content) => ({ role, content, thinking: null, timestamp: "2026-12-23T19:20:00.000000", metadata: {} });

async function openChat(browser, baseUrl, { width, height, isMobile = false }) {
  const fixtures = makeFixtures({ sessions: [SESSION], history: [row("user", "Where are we?"), row("assistant", MESSAGE)] });
  const view = await openPage(browser, baseUrl, fixtures, { viewport: { width, height }, isMobile });
  // Drawing is slow here on purpose. The editor changes its width while it opens, and a scroll that is still running
  // then ends where it began: the file stood at line 1 with the cursor on its line (#3697).
  await view.page.addInitScript(() => {
    const draw = window.requestAnimationFrame.bind(window);
    window.requestAnimationFrame = (callback) => draw(() => setTimeout(() => callback(performance.now()), 250));
  });
  const asked = [];
  const gone = new Set();
  await view.page.route(/\/sessions\/files-demo\/code\//, async (route) => {
    const url = new URL(route.request().url());
    const ok = (data) => route.fulfill({ json: { success: true, data } });
    if (url.pathname.endsWith("/fs/resolve")) {
      const { names } = route.request().postDataJSON();
      asked.push(names);
      return ok({ root: WS, files: Object.fromEntries(names.filter((name) => FILES[name]).map((name) => [name, `${WS}/${name}`])) });
    }
    if (url.pathname.endsWith("/folders")) return ok({ default: WS, folders: [{ path: WS, branch: "main" }] });
    if (url.pathname.endsWith("/fs/file")) {
      const name = url.searchParams.get("path").slice(WS.length + 1);
      if (!FILES[name] || gone.has(name)) {
        return route.fulfill({ status: 404, json: { success: false, error: { code: "not_found", message: "File not found." } } });
      }
      return ok({ path: `${WS}/${name}`, content: FILES[name], version: "1", mtime: 1 });
    }
    if (url.pathname.endsWith("/fs/list")) return ok({ path: WS, parent: "/", entries: [], next: null });
    if (url.pathname.endsWith("/fs/tree")) return ok({ path: WS, tree: [] });
    return ok({ status: {} });
  });
  await view.page.goto(`${baseUrl}/`, { waitUntil: "domcontentloaded", timeout: 120_000 });
  await link(view.page, "docs/launch-plan.md").waitFor({ timeout: 120_000 });
  return { ...view, asked, gone };
}

const link = (page, name) => page.getByRole("link", { name, exact: true });
const shoot = async (page, name) => {
  if (!outputDir) return;
  await fs.mkdir(outputDir, { recursive: true });
  await page.screenshot({ path: path.join(outputDir, `chat-file-links-3304-${name}.png`), animations: "disabled" });
};
async function backToChat(page, narrow) {
  if (narrow) await page.getByRole("button", { name: "Session Controls" }).click();
  await page.getByRole("button", { name: "Chat", exact: true }).click();
  if (narrow) await page.keyboard.press("Escape");
  await link(page, "docs/launch-plan.md").waitFor({ timeout: 120_000 });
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
  for (const [size, viewport] of Object.entries({
    1280: { width: 1280, height: 900 },
    820: { width: 820, height: 1100, isMobile: true },
    390: { width: 390, height: 844, isMobile: true },
  })) {
    const { context, page, pageErrors, asked, gone } = await openChat(browser, baseUrl, viewport);
    const narrow = viewport.width < 1024;
    assert.equal(asked.length, 1, "every name in the message is checked in one request");
    assert.equal(await page.locator('[data-slot="file-link"]').count(), 3, "two names and one Markdown link");
    assert.equal(await link(page, "docs/release-notes.md").count(), 0, "a file that does not exist is not a link");
    const overflow = () => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    assert.ok(await overflow() <= 0, `no sideways scroll at ${size}`);
    await shoot(page, `${size}-chat`);

    // The editor was never shown in this chat: the first click still lands on the line.
    await link(page, "src/checkout/totals.ts:42").click();
    await page.locator(".monaco-editor .view-line", { hasText: "line42 = 42" }).waitFor({ timeout: 120_000 });
    await until(() => page.locator(".monaco-editor .active-line-number").allInnerTexts().then((lines) => lines.includes("42")),
      "the cursor is not on line 42", 120_000);
    assert.ok(await overflow() <= 0, `no sideways scroll in the editor at ${size}`);
    await shoot(page, `${size}-editor`);

    // A Markdown link opens a second file in the same editor, and no browser tab.
    await backToChat(page, narrow);
    await link(page, "the plan").focus();
    await page.keyboard.press("Enter");
    await page.getByRole("heading", { name: "Launch plan" }).waitFor({ timeout: 120_000 });
    assert.equal(context.pages().length, 1, "no broken browser tab");

    if (size === "1280") {
      const closeTabs = page.getByRole("button", { name: "Close tab" });
      const openTabCount = await closeTabs.count();
      for (let index = 0; index < openTabCount && await closeTabs.count() > 0; index++) {
        await closeTabs.last().click({ force: true });
      }
      assert.equal(await closeTabs.count(), 0, "all editor tabs close before the file disappears");
      gone.add("docs/launch-plan.md");
      await backToChat(page, narrow);
      await link(page, "docs/launch-plan.md").click();
      await page.getByText("launch-plan.md could not be opened", { exact: false }).waitFor({ timeout: 120_000 });
      await shoot(page, `${size}-gone`);
    }
    assert.deepEqual(pageErrors, []);
    await context.close();
  }
  console.log("PASS: files named in chat open in the Code Editor at 1280, 820 and 390 px.");
} finally {
  await browser?.close();
  await new Promise((resolve, reject) => server.httpServer.close((error) => (error ? reject(error) : resolve())));
}
