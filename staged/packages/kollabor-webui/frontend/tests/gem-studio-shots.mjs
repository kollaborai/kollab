// Screenshots + assertions for the Gem Studio at phone, tablet and desktop
// widths, in dark and light tokens, global and focused (Properties) states,
// plus coarse and simulated hybrid-pointer passes proving >=44px touch targets.
// The engine is a fixture; the UI is the built app (identity in BUILD.txt).
//   node tests/gem-studio-shots.mjs <outDir> [width] [width/theme/pointer/surface]
// Proves issue #465 and the round-2 review: one-row activity tabs, highlighted
// Save, and 44px hit boxes on touch while the bar stays compact for mouse.
import crypto from "node:crypto";
import { execSync } from "node:child_process";
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(process.env.GEM_STUDIO_DIST || path.join(here, "../dist"));
const out = process.argv[2];
if (!out) throw new Error("Pass an output directory for screenshots and build evidence.");
const only = process.argv[3];
const onlyCase = process.argv[4];
const textScale = Number(process.env.GEM_STUDIO_TEXT_SCALE || 1);
const enableReset = process.env.GEM_STUDIO_ENABLE_RESET === "1";
const simulateSaveError = process.env.GEM_STUDIO_SAVE_ERROR === "1";
const displayName = process.env.GEM_STUDIO_TEST_NAME || "Sapphire";
const errorText = process.env.GEM_STUDIO_ERROR_TEXT || "TemporarySaveFailureWithoutAnySpacesToExerciseWrapping0123456789";
const viewportHeight = process.env.GEM_STUDIO_VIEWPORT_HEIGHT ? Number(process.env.GEM_STUDIO_VIEWPORT_HEIGHT) : null;
const recheckResize = process.env.GEM_STUDIO_RECHECK_RESIZE === "1";
if (!Number.isFinite(textScale) || textScale < 1 || textScale > 3) throw new Error("Text scale must be between 1 and 3.");
if (viewportHeight !== null && (!Number.isInteger(viewportHeight) || viewportHeight < 250)) throw new Error("Viewport height must be at least 250 CSS pixels.");
fs.mkdirSync(out, { recursive: true });

// Build identity: which head and which built artifact produced every shot.
const head = execSync("git rev-parse HEAD", { cwd: path.resolve(here, "../..") }).toString().trim();
const sha256 = (file) => crypto.createHash("sha256").update(fs.readFileSync(file)).digest("hex");
const assets = fs.readdirSync(path.join(root, "assets")).map((name) => `${name} ${sha256(path.join(root, "assets", name))}`);
fs.writeFileSync(
  path.join(out, "BUILD.txt"),
  [
    `built_at ${new Date().toISOString()}`,
    `git_head ${head}`,
    `text_scale ${textScale}`,
    `enable_reset ${enableReset}`,
    `simulate_save_error ${simulateSaveError}`,
    `error_text_length ${errorText.length}`,
    `test_name ${JSON.stringify(displayName)}`,
    `viewport_height ${viewportHeight ?? "default"}`,
    `recheck_resize ${recheckResize}`,
    `git_status ${JSON.stringify(execSync("git status --porcelain --untracked-files=no", { cwd: path.resolve(here, "../..") }).toString().trim())}`,
    `GemStudio.tsx ${sha256(path.join(here, "../src/components/gems/GemStudio.tsx"))}`,
    `harness ${sha256(fileURLToPath(import.meta.url))}`,
    `index.html ${sha256(path.join(root, "index.html"))}`,
    ...assets,
    "",
  ].join("\n"),
);
console.log(`build identity: head=${head} index=${sha256(path.join(root, "index.html"))} written to BUILD.txt`);

const types = {
  ".js": "text/javascript",
  ".css": "text/css",
  ".html": "text/html",
  ".svg": "image/svg+xml",
  ".png": "image/png",
};
const server = http
  .createServer((req, res) => {
    const file = path.join(root, new URL(req.url, "http://x").pathname);
    const target =
      file.startsWith(root) && fs.existsSync(file) && fs.statSync(file).isFile()
        ? file
        : path.join(root, "index.html");
    res.writeHead(200, {
      "content-type": types[path.extname(target)] ?? "application/octet-stream",
    });
    fs.createReadStream(target).pipe(res);
  })
  .listen(0, "127.0.0.1");
await new Promise((resolve) => server.on("listening", resolve));
if ([8080, 8081].includes(server.address().port)) throw new Error("Fixture selected a reserved port");
const base = `http://127.0.0.1:${server.address().port}`;
console.log(`fixture server ${base}`);

const pool = {
  agents: [
    // An omitted roster avatar follows the same Gem Studio fallback as the built-in gem.
    { name: "sapphire", display_name: displayName, color: [48, 96, 220], caste: "specialist", available: true, active: false, pool: true },
    { name: "lapis", display_name: "Lapis", avatar: { kind: "gem" }, color: [38, 84, 180], caste: "specialist", available: true, active: false, pool: true },
    { name: "peridot", display_name: "Peridot", avatar: { kind: "gem" }, color: [70, 160, 80], caste: "specialist", available: true, active: false, pool: true },
  ],
  live: [
    {
      name: "sapphire",
      agent_id: "demo-sapphire",
      state: "idle",
      current_task: "",
      solo: false,
      project: "/demo",
    },
  ],
  available: ["sapphire", "lapis", "peridot"],
  active: [],
};
const appearance = { season: "auto", gems: {}, home: "/demo" };
const answer = (url, method) => {
  const pathname = url.pathname.replace(/^\/api(?=\/)/, "");
  if (pathname === "/agents") return pool;
  if (pathname === "/agents/appearance") return appearance;
  const live = {
    session_id: "demo-session",
    name: "Demo",
    agent: "coder",
    identity: "sapphire",
    profile: "default",
    workspace: "/demo",
    external: false,
  };
  if (pathname === "/sessions") {
    return {
      sessions: [live],
      network: { device: "mac", folder: "/demo", live: true, remote: [], contacts: [], networks: [] },
      offline: [],
      hidden: [],
    };
  }
  if (pathname === "/sessions/demo-session") return live;
  if (pathname.endsWith("/history")) return { history: [], source: "mirror", stale: false, last_turn_error: null };
  if (pathname.endsWith("/permissions")) return { pending_prompts: [], approval_mode: "trust_all" };
  if (pathname === "/profiles") {
    return {
      active: "default",
      providers: [],
      profiles: [{ name: "default", provider: "openai_responses", model: "gpt-6-luna" }],
    };
  }
  return {};
};

const failures = [];
let captureCount = 0;
const rowRects = async (tabs) =>
  tabs.evaluateAll((nodes) => {
    const list = nodes[0]?.closest("[role='tablist'], [role='radiogroup']");
    return {
      oneRow: nodes
        .map((n) => Math.round(n.getBoundingClientRect().bottom))
        .every((b, _, a) => Math.abs(b - a[0]) <= 1),
      listHeight: list ? Math.round(list.getBoundingClientRect().height) : -1,
      boxes: nodes.map((n) => {
        const r = n.getBoundingClientRect();
        return { w: r.width, h: r.height };
      }),
      scroll: list ? { width: list.scrollWidth, client: list.clientWidth } : null,
    };
  });
const assertGlobalTabs = async (page, label, { maxListHeight }) => {
  const dialog = page.getByRole("dialog", { name: "Gem Studio" });
  const tabs = dialog.getByRole("radiogroup", { name: "Preview activity" }).getByRole("radio");
  await tabs.first().waitFor({ timeout: 8000 });
  const count = await tabs.count();
  if (count !== 7) failures.push(`${label}: expected 7 activity tabs, got ${count}`);
  const rows = await rowRects(tabs);
  if (!rows.oneRow) failures.push(`${label}: activity tabs wrapped onto multiple rows`);
  if (rows.listHeight < 0 || rows.listHeight > maxListHeight)
    failures.push(`${label}: activity tablist height ${rows.listHeight}px (max ${maxListHeight})`);
  return { rows, tabs };
};
const highlightOf = (page) =>
  page.evaluate(() => {
    const hex = getComputedStyle(document.documentElement).getPropertyValue("--highlight").trim().replace("#", "");
    const n = parseInt(hex.length === 3 ? hex.replace(/./g, (c) => c + c) : hex, 16);
    return `rgb(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255})`;
  });

const makeContext = async (browser, width, height, theme, extra = {}, simulateHybrid = false) => {
  const context = await browser.newContext({ viewport: { width, height }, ...extra });
  await context.addInitScript(() => {
    localStorage.setItem("kollab.setup-guide.v1", JSON.stringify({ step: "done", dismissed: true }));
    localStorage.setItem("kollab.whats-new.v1", JSON.stringify({ seenVersion: "999.999.999" }));
  });
  const page = await context.newPage();
  // Do not allow a fixture run to open a socket to any live local service.
  await page.routeWebSocket("**/*", (socket) => socket.close());
  page.on("console", (message) => {
    if (message.type() === "error" && !(simulateSaveError && message.text().includes("status of 503")))
      failures.push(`${width}/${theme}: console error: ${message.text()}`);
  });
  page.on("pageerror", (error) => failures.push(`${width}/${theme}: page error: ${error.message}`));
  await page.route("**/*", (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const engine = ["7433", "8080"].includes(url.port);
    if (simulateHybrid && url.origin === base && request.resourceType() === "stylesheet") {
      // Headless Chromium's touch emulation changes its primary pointer to
      // coarse; it cannot expose fine primary + coarse secondary. Exercise
      // the built any-pointer branch with the native fine pointer instead.
      // This simulates the CSS condition, not a physical hybrid device.
      const file = path.join(root, url.pathname);
      if (!file.startsWith(root) || !fs.existsSync(file)) {
        failures.push(`${width}/${theme}/hybrid: stylesheet not found`);
        return route.abort();
      }
      const css = fs.readFileSync(file, "utf8");
      const media = /@media\s*\(\s*any-pointer\s*:\s*coarse\s*\)/g;
      if (!media.test(css)) failures.push(`${width}/${theme}/hybrid: built CSS has no any-pointer coarse rule`);
      media.lastIndex = 0;
      return route.fulfill({ status: 200, contentType: "text/css", body: css.replace(media, "@media (pointer:fine)") });
    }
    if ((engine || url.origin === base) && url.pathname.endsWith("/events")) {
      return route.fulfill({ status: 200, contentType: "text/event-stream", body: "" });
    }
    if (simulateSaveError && request.method() === "PUT" && url.pathname.endsWith("/agents/appearance")) {
      return route.fulfill({ status: 503, contentType: "application/json",
        body: JSON.stringify({ detail: errorText }) });
    }
    if (engine || (url.origin === base && ["fetch", "xhr"].includes(request.resourceType()))) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(answer(url, request.method())),
      });
    }
    return url.origin === base ? route.continue() : route.abort();
  });
  await page.goto(base);
  await page.waitForTimeout(800);
  if (textScale !== 1) await page.addStyleTag({ content: `html { font-size: ${textScale * 100}% !important; }` });
  // The app pins the dark class (src/main.tsx); light is a token-level variant
  // captured by removing the class so both palettes are proven.
  if (theme === "light") await page.evaluate(() => document.documentElement.classList.remove("dark"));
  return { context, page };
};
const ensureSidebar = async (page) => {
  const target = page.locator('[data-sidebar="footer-actions"] button[aria-label="Help"]').first();
  if (await target.waitFor({ state: "visible", timeout: 1500 }).then(() => true).catch(() => false)) return true;

  const mobile = await page.evaluate(() => window.matchMedia("(max-width: 767px)").matches);
  const sidebar = mobile
    ? page.locator('[data-sidebar="sidebar"][data-mobile="true"]').first()
    : page.locator('[data-slot="sidebar"][data-state]').first();
  const state = await sidebar.getAttribute("data-state").catch(() => null);
  const open = mobile
    ? await sidebar.isVisible().catch(() => false)
    : state === "expanded";
  if (!open) {
    const toggle = page.locator('[data-sidebar="trigger"]').first();
    if (!(await toggle.waitFor({ state: "visible", timeout: 4000 }).then(() => true).catch(() => false))) return false;
    await toggle.click({ timeout: 3000 }).catch(() => {});
  }
  return target.waitFor({ state: "visible", timeout: 12000 }).then(() => true).catch(() => false);
};
const openStudio = async (page, label) => {
  // Whole-flow retry: verify the activity tabs are visible inside the same
  // window, and start each retry from a clean (Escape) state.
  let lastError = "no attempt completed";
  const tabs = page
    .getByRole("dialog", { name: "Gem Studio" })
    .getByRole("radiogroup", { name: "Preview activity" })
    .getByRole("radio");
  for (let attempt = 0; attempt < 3; attempt++) {
    try {
      // The studio opens from Agent Settings > Appearance; the footer has no icon for it (#2301).
      const opened = await openAppearance(page, label);
      if (!opened) throw new Error("Agent Settings did not open");
      const studioButton = page.getByRole("button", { name: "Open Gem Studio", exact: true }).last();
      await studioButton.waitFor({ state: "visible", timeout: 4000 });
      await studioButton.focus();
      await page.keyboard.press("Enter");
      await tabs.first().waitFor({ state: "visible", timeout: 6000 });
      const studioDialog = page.getByRole("dialog", { name: "Gem Studio" });
      const gems = studioDialog.getByRole("navigation", { name: "Gems" }).getByRole("button");
      await gems.first().waitFor({ state: "visible", timeout: 12000 });
      const expectedGems = pool.agents.filter((agent) => !agent.avatar || agent.avatar.kind === "gem").length;
      if (await gems.count() !== expectedGems)
        throw new Error(`all-gems list has ${await gems.count()} entries, expected ${expectedGems}`);
      if (await studioDialog.getByText("No Gems", { exact: true }).count())
        throw new Error("the fallback gem was not rendered in the preview");
      await studioDialog.getByText("Season · All Gems", { exact: true }).waitFor({ state: "visible", timeout: 12000 });
      return true;
    } catch (error) {
      lastError = error instanceof Error ? error.message : String(error);
      await page.keyboard.press("Escape").catch(() => {});
      await page.waitForTimeout(600);
    }
  }
  console.log(`${label}: openStudio gave up after 3 attempts: ${lastError}`);
  return false;
};
const openAppearance = async (page, label) => {
  // Follow the public path through Settings > Agent Settings > Appearance.
  let lastError = "no attempt completed";
  for (let attempt = 0; attempt < 3; attempt++) {
    try {
      await page.keyboard.press("Escape");
      await page.waitForTimeout(500);
      if (await page.evaluate(() => window.matchMedia("(max-width: 767px)").matches)) {
        await page.getByRole("button", { name: "Session Controls", exact: true }).click({ noWaitAfter: true });
        const controls = page.locator("[data-session-controls-sheet]");
        await controls.waitFor({ state: "visible", timeout: 6000 });
        await controls.getByRole("button", { name: "Settings", exact: true }).click({ noWaitAfter: true });
      } else {
        if (!(await ensureSidebar(page))) throw new Error("sidebar did not open");
        const settingsButton = page
          .locator('[data-sidebar="footer-actions"]')
          .getByRole("button", { name: "Settings", exact: true });
        await settingsButton.focus();
        await page.keyboard.press("Enter");
      }
      const scope = page.getByRole("group", { name: "Settings scope" });
      const agentSettings = scope.getByRole("button", { name: "Agent Settings", exact: true });
      await agentSettings.focus();
      await page.keyboard.press("Enter");
      const appearance = page
        .getByRole("navigation", { name: "Settings areas" })
        .getByRole("button", { name: "Appearance", exact: true });
      await appearance.waitFor({ state: "visible", timeout: 6000 });
      await appearance.focus();
      await page.keyboard.press("Enter");
      const dialog = page
        .getByRole("dialog")
        .filter({ has: page.getByRole("tablist", { name: "Look" }) })
        .last();
      const lookTabs = dialog.getByRole("tablist", { name: "Look" }).getByRole("tab");
      await lookTabs.first().waitFor({ state: "visible", timeout: 6000 });
      return { dialog, count: await lookTabs.count(), look: await rowRects(lookTabs) };
    } catch (error) {
      lastError = error instanceof Error ? error.message : String(error);
      await page.waitForTimeout(600);
    }
  }
  console.log(`${label}: openAppearance gave up after 3 attempts: ${lastError}`);
  return null;
};
const verifyHeaderScroll = async (page, dialog, label) => {
  const header = dialog.locator('[data-slot="dialog-header"]');
  const before = await header.evaluate((node) => ({ client: node.clientHeight, scroll: node.scrollHeight, tabIndex: node.tabIndex }));
  if ((before.tabIndex === 0) !== (before.scroll > before.client + 1))
    failures.push(`${label}/header: introduction tab stop does not match its overflow ${JSON.stringify(before)}`);
  if (before.scroll > before.client + 1) {
    await header.focus();
    await page.keyboard.press("Shift+Tab");
    await page.keyboard.press("Tab");
    if (!(await header.evaluate((node) => document.activeElement === node)))
      failures.push(`${label}/header: the scrollable introduction is not in keyboard tab order`);
    await page.keyboard.press("End");
    await page.waitForFunction((node) => node.scrollTop >= node.scrollHeight - node.clientHeight - 1,
      await header.elementHandle(), { timeout: 3000 }).catch(() => {});
    const bottom = await header.evaluate((node) => ({ focused: document.activeElement === node,
      visible: node.matches(":focus-visible"), shadow: getComputedStyle(node).boxShadow,
      top: node.scrollTop, max: node.scrollHeight - node.clientHeight }));
    if (!bottom.focused || !bottom.visible || !bottom.shadow.includes("inset") || bottom.top < bottom.max - 1)
      failures.push(`${label}/header: keyboard cannot visibly focus and scroll the introduction ${JSON.stringify(bottom)}`);
    await page.waitForTimeout(300); // Let the browser finish its End-key scroll before reversing it.
    await page.keyboard.press("Home");
    await page.waitForFunction((node) => node.scrollTop <= 1,
      await header.elementHandle(), { timeout: 3000 }).catch(() => {});
    if ((await header.evaluate((node) => node.scrollTop)) > 1)
      failures.push(`${label}/header: keyboard cannot scroll the introduction back to the top`);
    console.log(`${label}/header-scroll`, JSON.stringify({ before, bottom }));
  }
};
const verifyHeaderResize = async (page, dialog, label) => {
  const header = dialog.locator('[data-slot="dialog-header"]');
  const resized = await page.addStyleTag({ content: "html { font-size: 200% !important; }" });
  await page.waitForFunction(() => {
    const node = document.querySelector('[role="dialog"][data-state="open"] [data-slot="dialog-header"]');
    return node && node.scrollHeight > node.clientHeight + 1 && node.tabIndex === 0;
  });
  await header.focus();
  await page.keyboard.press("End");
  await page.waitForTimeout(150);
  if ((await header.evaluate((node) => node.scrollTop)) <= 0)
    failures.push(`${label}/header: introduction cannot scroll after text is enlarged`);
  await resized.evaluate((node) => node.remove());
  await page.waitForFunction(() => {
    const node = document.querySelector('[role="dialog"][data-state="open"] [data-slot="dialog-header"]');
    return node && node.scrollHeight <= node.clientHeight + 1 && node.tabIndex === -1;
  });
  await page.keyboard.press("Tab");
  const after = await page.evaluate(() => ({ text: document.activeElement?.textContent?.trim().replace(/\s+/g, " "),
    inside: Boolean(document.activeElement?.closest('[role="dialog"]')) }));
  if (!after.inside || !after.text?.startsWith("Sapphire"))
    failures.push(`${label}/header: Tab after shrinking text did not reach the first gem ${JSON.stringify(after)}`);
  console.log(`${label}/header-resize`, JSON.stringify(after));
};
const recordInitialFocus = async (page, dialog, label) => {
  const initial = await page.evaluateHandle(() => document.activeElement);
  const describe = () => page.evaluate(() => {
    const node = document.activeElement;
    return { tag: node?.tagName, text: node?.textContent?.trim().replace(/\s+/g, " ").slice(0, 80),
      label: node?.getAttribute("aria-label"), slot: node?.getAttribute("data-slot"), role: node?.getAttribute("role") };
  });
  const first = await describe();
  const inside = await dialog.evaluate((node) => node.contains(document.activeElement));
  if (!inside) failures.push(`${label}: opening the dialog did not put focus inside it`);
  const order = [first];
  for (let i = 0; i < 4; i++) {
    await page.keyboard.press("Tab");
    order.push(await describe());
  }
  await initial.evaluate((node) => node.focus());
  await initial.dispose();
  console.log(`${label}/initial-focus-and-tabs`, JSON.stringify(order));
};
const verifyFooter = async (page, dialog, label, { error = false, embedded = false } = {}) => {
  const footer = dialog.locator('[data-slot="dialog-footer"]');
  // The region becomes a tab stop only after ResizeObserver sees overflow.
  await page.waitForFunction((node) => (node.tabIndex === 0) === (node.scrollHeight > node.clientHeight + 1), await footer.elementHandle());
  const info = await footer.evaluate((node) => {
    const rect = (element) => {
      const r = element.getBoundingClientRect();
      return { left: r.left, top: r.top, right: r.right, bottom: r.bottom, width: r.width, height: r.height };
    };
    const buttons = [...node.querySelectorAll("button")].map((button) => {
      const r = button.getBoundingClientRect();
      const hit = document.elementFromPoint((r.left + r.right) / 2, (r.top + r.bottom) / 2);
      const range = document.createRange();
      range.selectNodeContents(button);
      const resetLabel = button.querySelector("span.line-clamp-2");
      const contentRects = resetLabel ? [...button.children].map(rect) :
        [...range.getClientRects()].filter((item) => item.width && item.height)
          .map((item) => ({ left: item.left, right: item.right, top: item.top, bottom: item.bottom }));
      return { text: button.textContent.trim().replace(/\s+/g, " "), disabled: button.disabled, title: button.title,
        resetLabel: resetLabel ? { clamp: getComputedStyle(resetLabel).webkitLineClamp,
          overflow: getComputedStyle(resetLabel).overflow, clientHeight: resetLabel.clientHeight,
          scrollHeight: resetLabel.scrollHeight } : null,
        rect: rect(button), centerReceivesHit: button.contains(hit),
        contentRects };
    });
    const error = node.querySelector("p");
    return { footer: rect(node), dialog: rect(node.closest('[role="dialog"]')), buttons,
      scrollHeight: node.scrollHeight, clientHeight: node.clientHeight, tabIndex: node.tabIndex,
      error: error ? { text: error.textContent, rect: rect(error), scrollWidth: error.scrollWidth, clientWidth: error.clientWidth } : null,
      viewport: { left: 0, top: 0, right: innerWidth, bottom: innerHeight } };
  });
  const inside = (item, container) => item.left >= container.left - 0.75 && item.right <= container.right + 0.75 &&
    item.top >= container.top - 0.75 && item.bottom <= container.bottom + 0.75;
  const expected = error ? ["Cancel", "Save"] : embedded ? ["Reset ", "Open Gem Studio", "Save"] : ["Reset ", "Cancel", "Save"];
  if (info.buttons.length !== expected.length || info.buttons.some((button, index) =>
    index === 0 && !error ? !button.text.startsWith(expected[index]) : button.text !== expected[index]))
    failures.push(`${label}/footer: unexpected action order ${JSON.stringify(info.buttons.map((b) => b.text))}`);
  const scrollable = info.scrollHeight > info.clientHeight + 1;
  if (error && (!info.error || info.error.scrollWidth > info.error.clientWidth + 1 ||
      info.error.rect.left < info.footer.left - 0.75 || info.error.rect.right > info.footer.right + 0.75))
    failures.push(`${label}/footer: save error is clipped`);
  if (!error) {
    const reset = info.buttons[0];
    if (reset?.title !== reset?.text || reset?.resetLabel?.clamp !== "2" || reset?.resetLabel?.overflow !== "hidden" ||
        (await footer.getByRole("button", { name: `Reset ${displayName}`, exact: true }).count()) !== 1)
      failures.push(`${label}/footer: Reset does not expose the complete name and bounded label`);
  }
  for (const button of info.buttons) {
    if (!scrollable && (!inside(button.rect, info.footer) || !inside(button.rect, info.dialog) || !inside(button.rect, info.viewport)))
      failures.push(`${label}/footer: ${button.text} is clipped or outside the dialog`);
    if (button.contentRects.some((content) => !inside(content, button.rect)))
      failures.push(`${label}/footer: ${button.text} content is clipped`);
    if (!scrollable && !button.disabled && !button.centerReceivesHit)
      failures.push(`${label}/footer: ${button.text} center does not hit its button`);
  }
  for (let i = 0; i < info.buttons.length; i++) {
    for (let j = i + 1; j < info.buttons.length; j++) {
      const a = info.buttons[i].rect, b = info.buttons[j].rect;
      if (Math.min(a.right, b.right) - Math.max(a.left, b.left) > 0.75 &&
          Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 0.75)
        failures.push(`${label}/footer: ${info.buttons[i].text} overlaps ${info.buttons[j].text}`);
    }
  }
  console.log(`${label}/footer`, JSON.stringify(info));
  if (scrollable) {
    await footer.focus();
    await page.keyboard.press("Shift+Tab");
    await page.keyboard.press("Tab");
    await page.keyboard.press("End");
    await page.waitForFunction((node) => node.scrollTop >= node.scrollHeight - node.clientHeight - 1,
      await footer.elementHandle(), { timeout: 3000 }).catch(() => {});
    const bottom = await footer.evaluate((node) => ({ focused: document.activeElement === node,
      visible: node.matches(":focus-visible"), shadow: getComputedStyle(node).boxShadow,
      top: node.scrollTop, max: node.scrollHeight - node.clientHeight }));
    if (!bottom.focused || !bottom.visible || !bottom.shadow.includes("inset") || bottom.top < bottom.max - 1)
      failures.push(`${label}/footer: keyboard cannot visibly focus and scroll the actions ${JSON.stringify(bottom)}`);
    await page.waitForTimeout(300); // Let the browser finish its End-key scroll before reversing it.
    await page.keyboard.press("Home");
    await page.waitForFunction((node) => node.scrollTop <= 1,
      await footer.elementHandle(), { timeout: 3000 }).catch(() => {});
    const top = await footer.evaluate((node) => node.scrollTop);
    if (top > 1) failures.push(`${label}/footer: keyboard cannot return to the top of the actions (${top}px)`);
    console.log(`${label}/footer-scroll`, JSON.stringify(bottom));
    for (let i = 0; i < info.buttons.length; i++) {
      const button = footer.locator("button").nth(i);
      await button.evaluate((node) => {
        const region = node.closest('[data-slot="dialog-footer"]');
        const r = node.getBoundingClientRect(), f = region.getBoundingClientRect();
        region.scrollTop += (r.top + r.bottom - f.top - f.bottom) / 2;
      });
      const visible = await button.evaluate((node) => {
        const r = node.getBoundingClientRect(), region = node.closest('[data-slot="dialog-footer"]').getBoundingClientRect();
        const hit = document.elementFromPoint((r.left + r.right) / 2, (r.top + r.bottom) / 2);
        return { contained: r.left >= region.left - 0.75 && r.right <= region.right + 0.75 &&
            r.top >= region.top - 0.75 && r.bottom <= region.bottom + 0.75,
          centerReceivesHit: node.contains(hit) };
      });
      if (!visible.contained || (!info.buttons[i].disabled && !visible.centerReceivesHit))
        failures.push(`${label}/footer: ${info.buttons[i].text} cannot be revealed and hit ${JSON.stringify(visible)}`);
    }
  }
  if (error) {
    const text = await footer.evaluate((node) => {
      const paragraph = node.querySelector("p");
      const textNode = paragraph.firstChild;
      const range = document.createRange();
      range.selectNodeContents(textNode);
      const lineCount = range.getClientRects().length;
      let visibleLines = 0;
      for (let i = 0; i < lineCount; i++) {
        let region = node.getBoundingClientRect();
        let line = range.getClientRects()[i];
        node.scrollTop += (line.top + line.bottom - region.top - region.bottom) / 2;
        region = node.getBoundingClientRect();
        line = range.getClientRects()[i];
        if (line.left >= region.left - 0.75 && line.right <= region.right + 0.75 &&
            line.top >= region.top - 0.75 && line.bottom <= region.bottom + 0.75) visibleLines++;
      }
      return { lineCount, visibleLines };
    });
    if (!text.lineCount || text.visibleLines !== text.lineCount)
      failures.push(`${label}/footer: not every error line can be read by scrolling ${JSON.stringify(text)}`);
    console.log(`${label}/footer-error-lines`, JSON.stringify(text));
    const cancel = footer.getByRole("button", { name: "Cancel" });
    const save = footer.getByRole("button", { name: "Save" });
    if (scrollable) {
      await footer.focus();
      await page.keyboard.press("Tab");
    } else {
      await cancel.focus();
      await page.keyboard.press("Shift+Tab");
      await page.keyboard.press("Tab");
    }
    const focusState = (button) => button.evaluate((node) => {
      const r = node.getBoundingClientRect(), region = node.closest('[data-slot="dialog-footer"]').getBoundingClientRect();
      return { focused: document.activeElement === node && node.matches(":focus-visible"),
        shadow: getComputedStyle(node).boxShadow,
        roomForRing: r.left - 3 >= region.left && r.right + 3 <= region.right &&
          r.top - 3 >= region.top && r.bottom + 3 <= region.bottom };
    });
    await page.waitForTimeout(250);
    const cancelFocus = await focusState(cancel);
    const cancelError = await footer.getByRole("alert").textContent();
    await page.keyboard.press("Tab");
    await page.waitForTimeout(250);
    const saveFocus = await focusState(save);
    const saveError = await footer.getByRole("alert").textContent();
    if (!cancelFocus.focused || !cancelFocus.shadow.includes("3px") || !cancelFocus.roomForRing ||
        !saveFocus.focused || !saveFocus.shadow.includes("3px") || !saveFocus.roomForRing ||
        cancelError !== info.error?.text || saveError !== info.error?.text)
      failures.push(`${label}/footer: Cancel or Save cannot receive focus while the error remains`);
    console.log(`${label}/footer-error-focus`, JSON.stringify({ cancelFocus, saveFocus,
      alertRetained: cancelError === info.error?.text && saveError === info.error?.text }));
  }
  if (enableReset && !error) {
    const reset = footer.getByRole("button", { name: /^Reset / });
    const cancel = footer.getByRole("button", { name: "Cancel" });
    const save = footer.getByRole("button", { name: "Save" });
    if (await reset.isDisabled()) failures.push(`${label}/footer: Reset was not enabled by editing the look`);
    await reset.focus();
    await page.keyboard.press("Shift+Tab");
    await page.keyboard.press("Tab");
    for (const [name, button] of [["Reset", reset], ["Cancel", cancel], ["Save", save]]) {
      await page.waitForTimeout(250); // The focus ring has a short transition.
      const focus = await button.evaluate((node) => {
        const r = node.getBoundingClientRect();
        const footer = node.closest('[data-slot="dialog-footer"]').getBoundingClientRect();
        return { focused: document.activeElement === node, visible: node.matches(":focus-visible"),
          shadow: getComputedStyle(node).boxShadow,
          roomForRing: r.left - 3 >= footer.left && r.right + 3 <= footer.right &&
            r.top - 3 >= footer.top && r.bottom + 3 <= footer.bottom };
      });
      if (!focus.focused || !focus.visible || !focus.shadow.includes("3px") || !focus.roomForRing)
        failures.push(`${label}/footer: ${name} keyboard focus ring is missing or clipped ${JSON.stringify(focus)}`);
      if (name !== "Save") await page.keyboard.press("Tab");
    }
    await page.screenshot({ path: path.join(out, `footer-focus-${label.replaceAll("/", "-")}.png`) });
  }
};
const verifyTabBar = async (page, dialog, barName, expectedCount, label, touch, largeTargets = touch) => {
  const activity = barName === "Preview activity";
  const list = dialog.getByRole(activity ? "radiogroup" : "tablist", { name: barName });
  const tabs = list.getByRole(activity ? "radio" : "tab");
  const selectedAttribute = activity ? "aria-checked" : "aria-selected";
  const assertRelationship = async () => {
    const info = await list.evaluate((node, isActivity) => {
      const items = [...node.querySelectorAll(isActivity ? '[role="radio"]' : '[role="tab"]')];
      const selected = items.filter((item) => item.getAttribute(isActivity ? "aria-checked" : "aria-selected") === "true");
      if (isActivity) return { selectedCount: selected.length, orphanedControls: items.filter((item) => {
        const id = item.getAttribute("aria-controls");
        return id && !document.getElementById(id);
      }).length, tabCount: node.querySelectorAll('[role="tab"]').length };
      const item = selected[0];
      const panel = item && document.getElementById(item.getAttribute("aria-controls"));
      return { selectedCount: selected.length, role: panel?.getAttribute("role"),
        labelledBy: panel?.getAttribute("aria-labelledby"), itemId: item?.id, hidden: panel?.hidden };
    }, activity);
    if (info.selectedCount !== 1 || (activity && (info.orphanedControls || info.tabCount)) ||
        (!activity && (info.role !== "tabpanel" || info.labelledBy !== info.itemId || info.hidden)))
      failures.push(`${label}/${barName}: invalid selected control relationship ${JSON.stringify(info)}`);
  };
  await tabs.first().waitFor({ state: "visible", timeout: 8000 });
  // Large text can place the next row below the viewport. Reach it as a user
  // would before testing its wheel, focus and target geometry.
  await list.scrollIntoViewIfNeeded();
  if (await tabs.count() !== expectedCount) {
    failures.push(`${label}/${barName}: expected ${expectedCount} tabs, got ${await tabs.count()}`);
    return;
  }
  const rows = await rowRects(tabs);
  if (!rows.oneRow) failures.push(`${label}/${barName}: tabs wrapped`);
  if (largeTargets && rows.listHeight < 44)
    failures.push(`${label}/${barName}: row is shorter than its touch targets`);
  if (!largeTargets && textScale === 1 && rows.listHeight > 38)
    failures.push(`${label}/${barName}: mouse-only row lost its compact size`);
  if (largeTargets) {
    for (const [i, box] of rows.boxes.entries()) {
      if (box.w < 43.99 || box.h < 43.99)
        failures.push(`${label}/${barName}: tab ${i} target ${box.w}x${box.h}, need >=44x44`);
    }
  }
  const clippedLabels = await tabs.evaluateAll((nodes) => nodes.flatMap((node, index) => {
    const item = node.getBoundingClientRect();
    const range = document.createRange();
    range.selectNodeContents(node);
    const text = range.getBoundingClientRect();
    return text.top < item.top - 0.75 || text.bottom > item.bottom + 0.75 ? [index] : [];
  }));
  if (clippedLabels.length) failures.push(`${label}/${barName}: labels clipped vertically at ${clippedLabels.join(",")}`);
  const measure = () => list.evaluate((node) => {
    const listRect = node.getBoundingClientRect();
    const dialogRect = node.closest('[role="dialog"]').getBoundingClientRect();
    const children = [...node.querySelectorAll('[role="tab"], [role="radio"]')];
    const rect = (item) => {
      const r = item.getBoundingClientRect();
      return { left: r.left, right: r.right, top: r.top, bottom: r.bottom };
    };
    return { list: rect(node), dialog: rect(node.closest('[role="dialog"]')), first: rect(children[0]),
      last: rect(children.at(-1)), scrollWidth: node.scrollWidth, clientWidth: node.clientWidth,
      scrollLeft: node.scrollLeft, nodeWidth: listRect.width, dialogWidth: dialogRect.width };
  });
  await list.evaluate((node) => { node.scrollLeft = 0; });
  await page.waitForTimeout(80);
  const first = await measure();
  const inside = (item, container) => item.left >= container.left - 0.75 && item.right <= container.right + 0.75;
  if (!inside(first.list, first.dialog)) failures.push(`${label}/${barName}: tablist spills outside the dialog`);
  if (!inside(first.first, first.list) || !inside(first.first, first.dialog))
    failures.push(`${label}/${barName}: first tab is clipped at initial scroll position`);
  if (first.scrollWidth > first.clientWidth + 1) {
    const box = await list.boundingBox();
    if (touch) {
      const cdp = await page.context().newCDPSession(page);
      await cdp.send("Input.synthesizeScrollGesture", {
        x: box.x + box.width * 0.8, y: box.y + box.height / 2,
        xDistance: -Math.min(200, box.width * 0.6), yDistance: 0,
        gestureSourceType: "touch", speed: 800,
      });
      await cdp.detach();
    } else {
      await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
      await page.mouse.wheel(200, 0);
    }
    await page.waitForTimeout(150);
    const gestureScroll = await list.evaluate((node) => node.scrollLeft);
    if (gestureScroll <= 0) failures.push(`${label}/${barName}: ${touch ? "swipe" : "horizontal wheel"} did not scroll`);
    console.log(`${label}/${barName}/gesture`, JSON.stringify({ gestureScroll, touch }));
  }
  await list.evaluate((node) => { node.scrollLeft = node.scrollWidth; });
  await page.waitForTimeout(80);
  const last = await measure();
  if (!inside(last.last, last.list) || !inside(last.last, last.dialog))
    failures.push(`${label}/${barName}: last tab cannot be fully revealed`);
  if (last.scrollWidth > last.clientWidth + 1 && last.scrollLeft <= 0)
    failures.push(`${label}/${barName}: overflowing tablist did not scroll`);
  if (touch) await tabs.last().tap();
  else await tabs.last().click();
  if (await tabs.last().getAttribute(selectedAttribute) !== "true")
    failures.push(`${label}/${barName}: last tab was not selected by ${touch ? "tap" : "click"}`);
  await assertRelationship();
  await list.evaluate((node) => { node.scrollLeft = 0; });
  if (touch) await tabs.first().tap();
  else await tabs.first().click();
  if (await tabs.first().getAttribute(selectedAttribute) !== "true")
    failures.push(`${label}/${barName}: first tab was not selected by ${touch ? "tap" : "click"}`);
  await assertRelationship();
  await tabs.first().focus();
  await page.waitForTimeout(100);
  await page.keyboard.press("End");
  await page.waitForTimeout(150); // Radix schedules keyboard focus after the key handler.
  const focusedLast = await tabs.last().evaluate((node) => document.activeElement === node);
  if (!focusedLast) failures.push(`${label}/${barName}: End did not focus the last tab`);
  if (await tabs.last().getAttribute(selectedAttribute) !== "true")
    failures.push(`${label}/${barName}: End did not select the last tab`);
  await assertRelationship();
  await page.keyboard.press("Home");
  await page.waitForTimeout(150);
  const focusedFirst = await tabs.first().evaluate((node) => document.activeElement === node);
  if (!focusedFirst) failures.push(`${label}/${barName}: Home did not focus the first tab`);
  if (await tabs.first().getAttribute(selectedAttribute) !== "true")
    failures.push(`${label}/${barName}: Home did not select the first tab`);
  await assertRelationship();
  await page.keyboard.press("Shift+Tab");
  await page.waitForTimeout(120);
  const previousFocus = await page.evaluate(() => ({ tag: document.activeElement?.tagName, text: document.activeElement?.textContent?.trim().slice(0, 60), label: document.activeElement?.getAttribute("aria-label") }));
  await page.keyboard.press("Tab");
  await page.waitForTimeout(80);
  const tabFocus = await tabs.first().evaluate((node) => document.activeElement === node);
  if (!tabFocus) failures.push(`${label}/${barName}: Tab did not return focus to the selected tab`);
  const focusRings = [];
  for (const [position, index] of [["first", 0], ["middle", Math.floor(expectedCount / 2)], ["last", expectedCount - 1]]) {
    await page.keyboard.press("Home");
    await page.waitForTimeout(120);
    for (let step = 0; step < index; step++) {
      await page.keyboard.press("ArrowRight");
      await page.waitForTimeout(40);
    }
    await page.waitForTimeout(120);
    const focus = await tabs.nth(index).evaluate((node) => {
      const group = node.closest('[role="tablist"], [role="radiogroup"]');
      const item = node.getBoundingClientRect();
      const clip = group.getBoundingClientRect();
      return { focused: document.activeElement === node, focusVisible: node.matches(":focus-visible"),
        shadow: getComputedStyle(node).boxShadow,
        item: { left: item.left, right: item.right, top: item.top, bottom: item.bottom },
        clip: { left: clip.left, right: clip.right, top: clip.top, bottom: clip.bottom },
        contained: item.left >= clip.left - 1 && item.right <= clip.right + 1 &&
          item.top >= clip.top - 1 && item.bottom <= clip.bottom + 1 };
    });
    if (!focus.focused || !focus.focusVisible || !focus.shadow.includes("inset") || !focus.contained)
      failures.push(`${label}/${barName}: ${position} focus indicator is missing or clipped ${JSON.stringify(focus)}`);
    if (await tabs.nth(index).getAttribute(selectedAttribute) !== "true")
      failures.push(`${label}/${barName}: ${position} keyboard focus did not select its control`);
    await assertRelationship();
    focusRings.push({ position, ...focus });
    if (!touch) await list.screenshot({ path: path.join(out, `focus-${label.replaceAll("/", "-")}-${barName.replaceAll(" ", "-")}-${position}.png`) });
  }
  await list.evaluate((node) => { node.scrollLeft = 0; });
  console.log(`${label}/${barName}`, JSON.stringify({ boxes: rows.boxes, first, last, focusedFirst, focusedLast, previousFocus, tabFocus, focusRings }));
};

const capture = async (browser, name, width, height, theme, surface, pointer) => {
  captureCount += 1;
  const touch = pointer === "coarse";
  const hybrid = pointer === "hybrid";
  const label = `${name}/${theme}/${pointer}/${surface}`;
  const extra = touch ? { isMobile: true, hasTouch: true, deviceScaleFactor: 2 } : {};
  const { context, page } = await makeContext(browser, width, height, theme, extra, hybrid);
  try {
    const media = await page.evaluate(() => ({
      coarse: matchMedia("(pointer: coarse)").matches,
      fine: matchMedia("(pointer: fine)").matches,
      anyCoarse: matchMedia("(any-pointer: coarse)").matches,
    }));
    if (media.coarse !== touch || media.anyCoarse !== touch)
      failures.push(`${label}: unexpected native pointer media ${JSON.stringify(media)}`);
    if (hybrid && !media.fine) failures.push(`${label}: hybrid simulation requires a native fine pointer`);
    console.log(`${label}/native-media`, JSON.stringify(media));
    if (!(await openStudio(page, label))) throw new Error("Gem Studio did not open");
    const dialog = page.getByRole("dialog", { name: "Gem Studio" });
    if (surface === "properties") {
      await page.screenshot({ path: path.join(out, `gem-studio-${name}-${theme}-${pointer}-${surface}.png`) });
      return;
    }
    await page.waitForTimeout(900); // Let the dialog animation settle before measuring.
    await recordInitialFocus(page, dialog, label);
    if (width < 1024) {
      await dialog.getByRole("tab", { name: "Hat", exact: true }).click();
      const choice = dialog.getByRole("button", { name: "Elf", exact: true });
      await choice.scrollIntoViewIfNeeded();
      await choice.click();
      const result = await dialog.getByRole("radiogroup", { name: "Preview activity" }).evaluate((node) => {
        const stage = node.closest("section");
        const scroll = stage.parentElement;
        const preview = stage.querySelector('[role="img"], img').getBoundingClientRect();
        const bounds = scroll.getBoundingClientRect();
        return { top: preview.top, bottom: preview.bottom, clipTop: bounds.top, clipBottom: bounds.bottom, scrollTop: scroll.scrollTop };
      });
      if (result.scrollTop <= 0 || result.top < result.clipTop - 1 || result.bottom > result.clipBottom + 1)
        failures.push(`${label}: scrolled preview is not visible ${JSON.stringify(result)}`);
      if (await choice.getAttribute("aria-pressed") !== "true") failures.push(`${label}: hat choice was not applied`);
      await page.screenshot({ path: path.join(out, `gem-studio-${name}-${theme}-${pointer}-${surface}-scrolled.png`) });
      if (onlyCase === `${name}/${theme}/${pointer}/${surface}`) return;
      await dialog.getByRole("radiogroup", { name: "Preview activity" }).evaluate((node) => { node.closest("section").parentElement.scrollTop = 0; });
      await dialog.getByRole("tab", { name: "Eyes", exact: true }).click();
    }
    await verifyHeaderScroll(page, dialog, label);
    if (recheckResize) await verifyHeaderResize(page, dialog, label);
    if (enableReset) {
      const randomLook = dialog.getByRole("button", { name: "Random Look" });
      await randomLook.scrollIntoViewIfNeeded();
      await randomLook.click();
    }
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth > innerWidth);
    if (overflow) failures.push(`${label}: document has horizontal overflow`);
    const save = dialog.getByRole("button", { name: /^Save$/ });
    await save.waitFor({ state: "visible", timeout: 8000 });
    await save.scrollIntoViewIfNeeded();
    // Enlarging text can move Save beneath the previous click position.
    // Measure its default highlight state, not the separate hover state.
    await page.mouse.move(0, 0);
    await page.waitForTimeout(350);
    const saveBg = await save.evaluate((node) => getComputedStyle(node).backgroundColor);
    const saveRect = await save.boundingBox();
    if (!saveRect || saveRect.x < 0 || saveRect.x + saveRect.width > width ||
        saveRect.y < 0 || saveRect.y + saveRect.height > height)
      failures.push(`${label}: Save is outside the viewport`);
    const highlight = await highlightOf(page);
    if (saveBg !== highlight) failures.push(`${label}: Save background ${saveBg} differs from highlight ${highlight}`);
    await page.screenshot({ path: path.join(out, `gem-studio-${name}-${theme}-${pointer}-${surface}.png`) });
    await verifyFooter(page, dialog, label);
    if (width === 390) {
      const scroll = await dialog.getByRole("radiogroup", { name: "Preview activity" }).evaluate((node) => {
        let parent = node.closest("section").parentElement;
        while (parent && getComputedStyle(parent).overflowY !== "auto") parent = parent.parentElement;
        if (!parent) return null;
        const before = parent.scrollTop;
        parent.scrollTop = parent.scrollHeight;
        const result = { scrollTop: parent.scrollTop, max: parent.scrollHeight - parent.clientHeight };
        parent.scrollTop = before;
        return result;
      });
      if (!scroll || (scroll.max > 1 && scroll.scrollTop < scroll.max - 1))
        failures.push(`${label}: dialog content cannot scroll to the bottom`);
      console.log(`${label}/vertical-scroll`, JSON.stringify(scroll));
    }
    await verifyTabBar(page, dialog, "Preview activity", 7, label, touch, touch || hybrid);
    if (width === 390) {
      const activity = dialog.getByRole("radiogroup", { name: "Preview activity" });
      await activity.evaluate((node) => { node.scrollLeft = node.scrollWidth; });
      await page.waitForTimeout(100);
      await page.screenshot({ path: path.join(out, `gem-studio-${name}-${theme}-${pointer}-${surface}-last.png`) });
      await activity.evaluate((node) => { node.scrollLeft = 0; });
    }
    await verifyTabBar(page, dialog, "Look", 6, label, touch, touch || hybrid);
    if (enableReset) {
      const reset = dialog.getByRole("button", { name: /^Reset / });
      await reset.click();
      if (!(await reset.isDisabled())) failures.push(`${label}/footer: Reset did not clear the edited look`);
      const randomLook = dialog.getByRole("button", { name: "Random Look" });
      await randomLook.scrollIntoViewIfNeeded();
      await randomLook.click();
      await dialog.getByRole("button", { name: "Save" }).click();
      if (simulateSaveError) {
        await dialog.getByRole("alert").waitFor({ state: "visible", timeout: 4000 });
        const initialError = await dialog.locator('[data-slot="dialog-footer"]').evaluate((node) => {
          const paragraph = node.querySelector('p[role="alert"]');
          const range = document.createRange();
          range.selectNodeContents(paragraph.firstChild);
          const first = range.getClientRects()[0], region = node.getBoundingClientRect();
          return { firstVisible: first && first.top >= region.top - 0.75 && first.bottom <= region.bottom + 0.75,
            focused: document.activeElement === node, overflow: node.scrollHeight > node.clientHeight + 1 };
        });
        if (!initialError.firstVisible || (initialError.overflow && !initialError.focused))
          failures.push(`${label}/footer: the beginning of the save error was not revealed and focused ${JSON.stringify(initialError)}`);
        console.log(`${label}/save-error-initial`, JSON.stringify(initialError));
        await verifyFooter(page, dialog, `${label}/save-error`, { error: true });
        await page.screenshot({ path: path.join(out, `footer-error-${label.replaceAll("/", "-")}.png`) });
        if (initialError.overflow) {
          const footer = dialog.locator('[data-slot="dialog-footer"]');
          await footer.evaluate((node) => { node.scrollTop = node.scrollHeight; });
          await Promise.all([
            page.waitForResponse((response) => response.status() === 503 &&
              response.request().method() === "PUT" && new URL(response.url()).pathname.endsWith("/agents/appearance"), { timeout: 5000 }),
            dialog.getByRole("button", { name: "Save" }).click(),
          ]);
          const revealedAgain = await page.waitForFunction(() => {
            const node = document.querySelector('[role="dialog"][data-state="open"] [data-slot="dialog-footer"]');
            const paragraph = node?.querySelector('p[role="alert"]');
            if (!paragraph) return false;
            const range = document.createRange();
            range.selectNodeContents(paragraph.firstChild);
            const first = range.getClientRects()[0], region = node.getBoundingClientRect();
            return first && first.top >= region.top - 0.75 && first.bottom <= region.bottom + 0.75 &&
              document.activeElement === node;
          }, null, { timeout: 4000 }).then(() => true).catch(() => false);
          if (!revealedAgain) failures.push(`${label}/footer: retrying the same failure did not reveal it again`);
          console.log(`${label}/save-error-retry`, JSON.stringify({ revealedAgain }));
        }
        await dialog.getByRole("button", { name: "Cancel" }).click();
      }
      if (!(await dialog.waitFor({ state: "hidden", timeout: 4000 }).then(() => true).catch(() => false)))
        failures.push(`${label}/footer: ${simulateSaveError ? "Cancel" : "Save"} did not close the dialog after editing`);
    }
  } catch (error) {
    failures.push(`${label}: ${String(error.message).split("\n")[0]}`);
  } finally {
    await context.close();
  }
};

// A focused non-gem has no activity row: Look is the first control in the
// dialog, so its tablist must also cycle correctly at the focus boundary.
const captureNonGem = async (browser, pointer) => {
  captureCount += 1;
  const touch = pointer === "coarse";
  const hybrid = pointer === "hybrid";
  const label = `390/dark/${pointer}/non-gem`;
  const oldAvatar = pool.agents[0].avatar;
  pool.agents[0].avatar = { kind: "initials" };
  const extra = touch ? { isMobile: true, hasTouch: true, deviceScaleFactor: 2 } : {};
  const { context, page } = await makeContext(browser, 390, viewportHeight ?? 844, "dark", extra, hybrid);
  try {
    const media = await page.evaluate(() => ({
      coarse: matchMedia("(pointer: coarse)").matches,
      fine: matchMedia("(pointer: fine)").matches,
      anyCoarse: matchMedia("(any-pointer: coarse)").matches,
    }));
    if (media.coarse !== touch || media.anyCoarse !== touch || (hybrid && !media.fine))
      failures.push(`${label}: unexpected native pointer media ${JSON.stringify(media)}`);
    console.log(`${label}/native-media`, JSON.stringify(media));
    if (!(await openStudio(page, label))) throw new Error("Gem Studio did not open");
    const result = await openAppearance(page, label);
    if (!result) throw new Error("Properties did not open");
    await page.waitForTimeout(900);
    await recordInitialFocus(page, result.dialog, label);
    // The embedded editor has no dialog introduction header; that belongs to the full studio.
    if (await result.dialog.getByRole("radiogroup", { name: "Preview activity" }).count())
      failures.push(`${label}: a non-gem unexpectedly has an activity row`);
    await page.screenshot({ path: path.join(out, `gem-studio-390-dark-${pointer}-non-gem.png`) });
    await verifyFooter(page, result.dialog, label, { embedded: true });
    await verifyTabBar(page, result.dialog, "Look", 2, label, touch, touch || hybrid);
  } catch (error) {
    failures.push(`${label}: ${String(error.message).split("\n")[0]}`);
  } finally {
    await context.close();
    pool.agents[0].avatar = oldAvatar;
  }
};

let browser;
try {
  browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || undefined });
  for (const [name, width, defaultHeight] of [
    ["390", 390, 844], ["820", 820, 1180], ["1440", 1440, 900],
  ].filter(([name]) => !only || name === only)) {
    const height = viewportHeight ?? defaultHeight;
    for (const theme of ["dark", "light"]) {
      for (const pointer of ["fine", "coarse", "hybrid"]) {
        for (const surface of ["global", "properties"]) {
          if (onlyCase && `${name}/${theme}/${pointer}/${surface}` !== onlyCase) continue;
          await capture(browser, name, width, height, theme, surface, pointer);
        }
      }
    }
  }
  if (!only || only === "390") {
    for (const pointer of ["coarse", "hybrid"]) {
      if (!onlyCase || onlyCase === `390/dark/${pointer}/non-gem`)
        await captureNonGem(browser, pointer);
    }
  }
} finally {
  if (browser) await browser.close();
  await new Promise((resolve, reject) => {
    server.close((error) => (error ? reject(error) : resolve()));
  });
}
if (!captureCount) throw new Error("No screenshot cases matched the requested filter.");
if (failures.length) throw new Error(failures.join("; "));
console.log("gem studio shots: PASS");
