// Build and exercise the native store bundle without a computer or relay.
// Run from this directory with:
//   node tests/phonelink-store-demo-2148-browser-proof.mjs [screenshot-dir]
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { createServer } from "node:http";
import { access, mkdir, readFile, stat } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(frontendRoot, "../../..");
const mobileRoot = path.join(repoRoot, "desktop/mobile");
const screenshotDir = path.resolve(
  process.argv[2] ?? path.join(frontendRoot, "dist/phonelink-store-proof"),
);
const appRoot = path.join(mobileRoot, "dist/phonelink/app");
const bannerText = "Demo — pair your computer to run real agents.";
const replyText = "This is a sample workspace, so nothing runs here. Pair a computer and your agents will do this on your own files.";
const mimeTypes = new Map([
  [".css", "text/css; charset=utf-8"],
  [".html", "text/html; charset=utf-8"],
  [".js", "text/javascript; charset=utf-8"],
  [".json", "application/json; charset=utf-8"],
  [".png", "image/png"],
]);

if (process.env.KOLLAB_PHONE_DEMO_SKIP_BUILD !== "1") {
  const build = spawnSync("npm", ["run", "build:store"], { cwd: frontendRoot, encoding: "utf8" });
  if (build.status !== 0) {
    process.stderr.write(build.stdout ?? "");
    process.stderr.write(build.stderr ?? "");
    throw new Error(`npm run build:store failed with status ${build.status}`);
  }
}
for (const file of ["phone-app.js", "phone-app.css"])
  await access(path.join(appRoot, file));
await mkdir(screenshotDir, { recursive: true });

const server = createServer(async (request, response) => {
  let pathname;
  try {
    pathname = decodeURIComponent(new URL(request.url ?? "/", "http://127.0.0.1").pathname);
  } catch {
    response.writeHead(400).end();
    return;
  }
  const relative = pathname === "/" ? "index.html" : pathname.slice(1);
  const file = path.resolve(mobileRoot, relative);
  if (file !== mobileRoot && !file.startsWith(`${mobileRoot}${path.sep}`)) {
    response.writeHead(403).end();
    return;
  }
  try {
    const body = await readFile(file);
    response.writeHead(200, { "Content-Type": mimeTypes.get(path.extname(file)) ?? "application/octet-stream" });
    response.end(request.method === "HEAD" ? undefined : body);
  } catch {
    response.writeHead(404).end();
  }
});

let browser;
try {
  await new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(0, "127.0.0.1", resolve);
  });
  const address = server.address();
  assert.ok(address && typeof address !== "string", "Store proof server did not bind a local port");
  const baseUrl = `http://127.0.0.1:${address.port}/index.html`;
  browser = await chromium.launch({
    ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}),
    args: process.platform === "linux" ? ["--no-sandbox"] : [],
  });

  for (const viewport of [
    { width: 390, height: 844, name: "390x844", mobile: true },
    { width: 820, height: 1180, name: "820x1180", mobile: false },
  ]) {
    const context = await browser.newContext({
      viewport: { width: viewport.width, height: viewport.height },
      deviceScaleFactor: 1,
      isMobile: viewport.mobile,
      hasTouch: true,
      colorScheme: "dark",
    });
    try {
      await context.addInitScript(() => {
        localStorage.setItem("kollab.phone.ai-consent", "1"); // asked before the link screen (#3380)
        localStorage.setItem("kollab.setup-guide.v1", JSON.stringify({ step: "done", dismissed: true }));
      });
      const page = await context.newPage();
      const pageErrors = [];
      const actualWebSockets = [];
      page.on("pageerror", (error) => pageErrors.push(error.message));
      page.on("console", (message) => {
        if (message.type() === "error") console.error(`Browser console: ${message.text()}`);
      });
      page.on("requestfailed", (request) => console.error(`Browser request failed: ${request.url()} ${request.failure()?.errorText ?? ""}`));
      page.on("websocket", (socket) => actualWebSockets.push(socket.url()));

      await page.goto(baseUrl, { waitUntil: "load" });
      await page.getByRole("button", { name: "Pair a Computer" }).waitFor();
      await page.getByRole("button", { name: "Try the Demo" }).waitFor();
      await page.screenshot({ path: path.join(screenshotDir, `start-${viewport.name}.png`), animations: "disabled" });
      await page.getByRole("button", { name: "Pair a Computer" }).click();
      await page.getByRole("button", { name: "Scan QR Code" }).waitFor();
      await page.getByRole("button", { name: "Paste Link Instead" }).waitFor();
      await page.goto(baseUrl, { waitUntil: "load" });
      await page.getByRole("button", { name: "Try the Demo" }).click();
      try {
        await page.getByText("Please check the config reload path and run its focused tests.").waitFor({ timeout: 60000 });
      } catch (error) {
        console.error("Demo launch state:", JSON.stringify(await page.evaluate(() => ({
          href: location.href,
          app: document.querySelector("#app")?.innerText ?? "",
          shell: document.querySelector("#kollab-phone-shell")?.innerText ?? "",
          rootHidden: document.querySelector("#root")?.hidden,
          root: document.querySelector("#root")?.innerText?.slice(0, 1200) ?? "",
          diagnostics: window.__KOLLAB_DEMO_DIAGNOSTICS__ ?? null,
        }))));
        throw error;
      }

      const assertDemoBanner = async () => {
        const banner = page.locator(".kollab-phone-banner");
        await banner.getByText(bannerText, { exact: true }).waitFor();
        await banner.getByRole("button", { name: "Pair a Computer" }).waitFor();
        const layout = await page.evaluate(() => {
          const bannerElement = document.querySelector(".kollab-phone-banner");
          const app = document.querySelector("#root > div");
          const message = bannerElement?.querySelector(".kollab-phone-banner-message");
          const pair = bannerElement?.querySelector("button");
          if (!bannerElement || !app || !message || !pair) return null;
          const messageRect = message.getBoundingClientRect();
          const pairRect = pair.getBoundingClientRect();
          const messageHit = document.elementFromPoint(messageRect.left + messageRect.width / 2, messageRect.top + messageRect.height / 2);
          const pairHit = document.elementFromPoint(pairRect.left + pairRect.width / 2, pairRect.top + pairRect.height / 2);
          return {
            banner: bannerElement.getBoundingClientRect().toJSON(),
            bannerColor: getComputedStyle(bannerElement).backgroundColor,
            app: app.getBoundingClientRect().toJSON(),
            viewportHeight: window.innerHeight,
            message: {
              text: message.textContent,
              color: getComputedStyle(message).color,
              opacity: getComputedStyle(message).opacity,
              visibility: getComputedStyle(message).visibility,
              rect: messageRect.toJSON(),
              hit: messageHit?.closest(".kollab-phone-banner") === bannerElement,
            },
            pair: {
              text: pair.textContent,
              color: getComputedStyle(pair).color,
              background: getComputedStyle(pair).backgroundColor,
              opacity: getComputedStyle(pair).opacity,
              visibility: getComputedStyle(pair).visibility,
              rect: pairRect.toJSON(),
              hit: pairHit?.closest(".kollab-phone-banner") === bannerElement,
            },
          };
        });
        if (process.env.KOLLAB_PHONE_DEMO_DEBUG) console.log(`Banner layout: ${JSON.stringify(layout)}`);
        assert.ok(layout, "Demo layout did not render");
        assert.ok(layout.app.bottom <= layout.banner.top + 1, `Demo banner covers app content: ${JSON.stringify(layout)}`);
        assert.ok(layout.banner.top - layout.app.bottom <= 2, `Demo app stops short of the banner: ${JSON.stringify(layout)}`);
        assert.ok(layout.banner.bottom <= layout.viewportHeight + 1, `Demo banner leaves the viewport: ${JSON.stringify(layout)}`);
        assert.ok(layout.message.hit && layout.pair.hit, `Demo banner controls are covered: ${JSON.stringify(layout)}`);
        assert.notEqual(layout.message.color, "rgba(0, 0, 0, 0)", `Demo banner message is transparent: ${JSON.stringify(layout)}`);
        assert.notEqual(layout.pair.color, "rgba(0, 0, 0, 0)", `Demo pairing action is transparent: ${JSON.stringify(layout)}`);
        assert.equal(layout.message.visibility, "visible", `Demo banner message is hidden: ${JSON.stringify(layout)}`);
        assert.equal(layout.pair.visibility, "visible", `Demo pairing action is hidden: ${JSON.stringify(layout)}`);
        assert.ok(layout.message.rect.width > 0 && layout.message.rect.height > 0 && layout.pair.rect.width > 0 && layout.pair.rect.height > 0, `Demo banner controls have no painted area: ${JSON.stringify(layout)}`);
        assert.notEqual(layout.message.color, layout.bannerColor, `Demo banner message has no contrast: ${JSON.stringify(layout)}`);
        assert.notEqual(layout.pair.color, layout.pair.background, `Demo pairing action has no contrast: ${JSON.stringify(layout)}`);
      };

      const selectView = async (name) => {
        await page.getByRole("button", { name: "Session Controls" }).click();
        await page.getByTestId(`${name}-tab`).click();
        await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))));
        await assertDemoBanner();
      };

      await assertDemoBanner();
      await page.locator("#root").getByText("I traced the reload path", { exact: false }).waitFor();
      await page.screenshot({ path: path.join(screenshotDir, `chat-${viewport.name}.png`), animations: "disabled" });

      // A typed message is answered in the chat, with no send error (#3292).
      await page.getByRole("textbox", { name: "Message input" }).fill("Plan a small settings page");
      await page.getByRole("button", { name: "Send message" }).click();
      await page.locator("#root").getByText(replyText, { exact: true }).waitFor();
      assert.deepEqual(await page.locator("#root").getByRole("alert").allInnerTexts(), [], "The demo chat shows an error after a send");
      assert.equal(await page.getByRole("textbox", { name: "Message input" }).inputValue(), "", "The sent message stayed in the composer");
      await page.screenshot({ path: path.join(screenshotDir, `chat-sent-${viewport.name}.png`), animations: "disabled" });

      // The phone sidebar is a sheet over the app: it ends above the banner too (#3292).
      if (viewport.mobile) {
        await page.getByRole("button", { name: "Toggle Sidebar" }).click();
        const settings = page.getByRole("dialog").getByRole("button", { name: "Settings" });
        await settings.waitFor();
        await page.waitForFunction(() => document.getAnimations().every((animation) => animation.playState !== "running" || animation.effect?.getTiming().iterations === Infinity));
        const [control, banner] = [await settings.boundingBox(), await page.locator(".kollab-phone-banner").boundingBox()];
        assert.ok(control.y + control.height <= banner.y, `The demo banner covers the sidebar's last row: ${JSON.stringify({ control, banner })}`);
        await page.screenshot({ path: path.join(screenshotDir, `sidebar-${viewport.name}.png`) });
        await page.keyboard.press("Escape");
        await page.getByRole("dialog").waitFor({ state: "detached" });
      }

      // The store app lists plugins without their code; the demo has none to list (#3297).
      await page.getByRole("button", { name: "Open Builder Properties" }).click();
      await page.getByText("App Settings", { exact: true }).click();
      await page.getByRole("button", { name: "Plugins", exact: true }).click();
      const plugins = page.getByRole("region", { name: "Plugins" });
      await plugins.getByText("This is not in the demo. Pair a computer to use it.").waitFor();
      assert.equal(await plugins.getByText("Loading plugins…").count(), 0, "Settings > Plugins never finishes loading");
      await page.evaluate(() => {
        const { unhandledFetches } = window.__KOLLAB_DEMO_DIAGNOSTICS__;
        unhandledFetches.splice(0, unhandledFetches.length, ...unhandledFetches.filter((request) => !["GET /plugins", "GET /sessions/demo-session/panels/config"].includes(request)));
      });
      await page.keyboard.press("Escape");

      await selectView("trajectory");
      await page.getByTestId("trajectory-view").waitFor();
      await page.getByText("3 tool calls requested", { exact: false }).waitFor();
      await page.getByText("tests/unit/test_reload.py", { exact: false }).waitFor();
      await page.screenshot({ path: path.join(screenshotDir, `records-${viewport.name}.png`), animations: "disabled" });

      await selectView("terminal");
      await page.locator("[data-terminal-view]").waitFor();
      await page.locator(".xterm-screen").waitFor();
      await page.waitForFunction(() => window.__KOLLAB_DEMO_DIAGNOSTICS__?.socketUrls.length === 1, null, { timeout: 30000 });
      await page.screenshot({ path: path.join(screenshotDir, `terminal-${viewport.name}.png`), animations: "disabled" });

      await selectView("code");
      await page.locator("[data-code-view]").waitFor();
      const filesSidebarToggle = page.getByRole("button", { name: "Files sidebar" });
      if (await filesSidebarToggle.count()) await filesSidebarToggle.click();
      await page.locator('[data-file-row-id="/demo/workspace/src"]').click();
      await page.locator('[data-file-row-id="/demo/workspace/src/reload.py"]').click();
      await page.getByText("def reload_config", { exact: false }).waitFor({ timeout: 30000 });
      await page.getByText("replace_active_config", { exact: false }).waitFor();
      if (await filesSidebarToggle.count()) await filesSidebarToggle.click();
      await page.locator('[data-file-row-id="/demo/workspace/src/reload.py"]').waitFor({ state: "visible" });
      await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))));
      await assertDemoBanner();
      await page.screenshot({ path: path.join(screenshotDir, `files-${viewport.name}.png`), animations: "disabled" });

      const blockedWrite = await page.evaluate(async () => {
        const response = await fetch("/sessions", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ agent: "default" }),
        });
        return { status: response.status, body: await response.json() };
      });
      assert.equal(blockedWrite.status, 403, "A demo write was not blocked");
      assert.match(blockedWrite.body.detail, /read-only/i);
      await assertDemoBanner();

      const diagnostics = await page.evaluate(() => window.__KOLLAB_DEMO_DIAGNOSTICS__);
      assert.deepEqual(diagnostics.unhandledFetches, [], "Demo requested data outside its fixture");
      assert.deepEqual(diagnostics.unhandledSockets, [], "Demo opened an unsupported socket");
      assert.ok(diagnostics.fixtureFetches.length > 0, "Demo did not use its fixture transport");
      assert.equal(diagnostics.writes.length, 1, `The demo write did not stay inside the read-only transport: ${JSON.stringify(diagnostics.writes)}`);
      assert.deepEqual(actualWebSockets, [], `A real WebSocket was opened in demo mode: ${actualWebSockets.join(", ")}`);
      assert.deepEqual(pageErrors, [], `The demo raised browser errors: ${pageErrors.join("; ")}`);

      await page.locator(".kollab-phone-banner").getByRole("button", { name: "Pair a Computer" }).click();
      await page.waitForURL(/relink=1/);
      await page.getByRole("button", { name: "Scan QR Code" }).waitFor();
      await page.getByRole("button", { name: "Paste Link Instead" }).waitFor();

      console.log(`PASS demo chat, records, terminal, files, blocked writes, banner and offline transport at ${viewport.name}.`);
    } finally {
      await context.close();
    }
  }
  for (const name of ["chat-390x844.png", "terminal-390x844.png", "files-390x844.png", "chat-820x1180.png", "terminal-820x1180.png", "files-820x1180.png"]) {
    const file = path.join(screenshotDir, name);
    const fileStat = await stat(file);
    assert.ok(fileStat.size > 0, `Screenshot is empty: ${file}`);
  }
  console.log(`Screenshots: ${screenshotDir}`);
} finally {
  await browser?.close();
  await new Promise((resolve) => server.close(resolve));
}
