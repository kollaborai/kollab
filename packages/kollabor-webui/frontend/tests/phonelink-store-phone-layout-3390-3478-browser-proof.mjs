// Run after `npm run build:store` with:
//   node tests/phonelink-store-phone-layout-3390-3478-browser-proof.mjs [screenshot-dir]
// CHROME_PATH optionally selects a Chromium executable.
// Opens the store app's demo. On its side, the phone's camera cutout covers nothing in the panels that slide in (#3390).
// Upright, Git shows what changed and one tap opens the diff (#3478).
import assert from "node:assert/strict";
import { mkdir, readFile } from "node:fs/promises";
import { createServer } from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const mobileRoot = path.resolve(frontendRoot, "../../../desktop/mobile");
const shots = path.resolve(process.argv[2] ?? path.join(frontendRoot, "dist/phonelink-store-proof"));
const types = { ".css": "text/css", ".html": "text/html", ".js": "text/javascript", ".json": "application/json", ".png": "image/png" };

const server = createServer(async (request, response) => {
  const file = path.join(mobileRoot, new URL(request.url, "http://127.0.0.1").pathname);
  const body = await readFile(file).catch(() => null);
  response.writeHead(body ? 200 : 404, { "Content-Type": types[path.extname(file)] ?? "application/octet-stream" });
  response.end(body ?? undefined);
});
await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
await mkdir(shots, { recursive: true });
const browser = await chromium.launch({
  ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}),
  args: process.platform === "linux" ? ["--no-sandbox"] : [],
});

/** The demo in a window of this size, closed again after `check`. */
async function demo(viewport, touch, check) {
  const context = await browser.newContext({ viewport, isMobile: touch, hasTouch: touch, colorScheme: "dark", reducedMotion: "reduce" });
  const page = await context.newPage();
  page.setDefaultTimeout(60_000); // a busy CI machine is slow, not wrong
  await page.goto(`http://127.0.0.1:${server.address().port}/index.html?demo=1`);
  await page.getByRole("textbox", { name: "Message input" }).waitFor();
  const button = (name) => page.getByRole("button", { name, exact: true }).first();
  const press = (target) => (touch ? target.tap() : target.click());
  await check({ context, page, button, press, shot: (name) => page.screenshot({ path: path.join(shots, `${name}.png`), animations: "disabled" }) });
  await context.close();
}

try {
  await demo({ width: 956, height: 440 }, true, async ({ context, page, button, press, shot }) => {
    const devtools = await context.newCDPSession(page);
    /** Where a panel's first picture starts, where its last row ends, and how much room its content has. */
    const measure = async (opener, panel, name, cutout) => {
      await devtools.send("Emulation.setSafeAreaInsetsOverride", {
        insets: { left: cutout, leftMax: cutout, right: cutout, rightMax: cutout, bottom: 20, bottomMax: 20 },
      });
      await press(button(opener));
      await panel.waitFor();
      await panel.evaluate((element) => Promise.all(element.getAnimations().map((animation) => animation.finished)));
      const found = await panel.evaluate((element) => {
        const boxes = [...element.querySelectorAll("button, canvas, input")].map((child) => child.getBoundingClientRect()).filter((box) => box.width > 1);
        return { left: Math.min(...boxes.map((box) => box.left)), right: Math.max(...boxes.map((box) => box.right)), room: element.clientWidth };
      });
      await shot(`3390-${name}-cutout-${cutout}`);
      await page.keyboard.press("Escape");
      await panel.waitFor({ state: "detached" });
      return found;
    };
    const agents = page.locator('[data-slot="sidebar"][data-mobile="true"]');
    const session = page.locator("[data-session-controls-sheet]");
    for (const [opener, panel, name] of [["Toggle Sidebar", agents, "agents"], ["Session Controls", session, "session"]]) {
      const plain = await measure(opener, panel, name, 0);
      const beside = await measure(opener, panel, name, 62);
      if (name === "agents") assert.ok(beside.left >= 62, `the agent list starts at ${beside.left}px, under the cutout`);
      else assert.ok(beside.right <= 956 - 62, `the session rows end at ${beside.right}px, under the cutout`);
      assert.equal(beside.room, plain.room, `${name}: the content keeps its room`);
      console.log(`PASS: ${name} from ${beside.left} to ${beside.right}px beside a 62px cutout, ${plain.left} to ${plain.right}px without one`);
    }
  });

  // Windows in the middle stay clear of both sides, here on the narrowest phone with a cutout.
  await demo({ width: 812, height: 375 }, true, async ({ context, page, button, press, shot }) => {
    const devtools = await context.newCDPSession(page);
    await devtools.send("Emulation.setSafeAreaInsetsOverride", { insets: { left: 50, leftMax: 50, right: 50, rightMax: 50 } });
    const clear = async (name) => {
      const dialog = page.locator('[data-slot="dialog-content"][data-state="open"]').last();
      await dialog.waitFor();
      await dialog.evaluate((element) => Promise.all(element.getAnimations().map((animation) => animation.finished)));
      const [left, right] = await dialog.evaluate((element) => {
        const boxes = [...element.querySelectorAll("button, h1, h2, input, img")].map((child) => child.getBoundingClientRect()).filter((box) => box.width > 1);
        return [Math.min(...boxes.map((box) => box.left)), Math.max(...boxes.map((box) => box.right))];
      });
      await shot(`3390-${name}-812`);
      assert.ok(left >= 50 && right <= 812 - 50, `${name} lies from ${left} to ${right}px, under the cutout`);
      console.log(`PASS: ${name} from ${left} to ${right}px beside a 50px cutout`);
    };
    for (const opener of ["Settings", "Apps", "Agents"]) {
      await press(button("Toggle Sidebar"));
      await press(button(opener));
      await clear(opener.toLowerCase());
      await page.keyboard.press("Escape");
    }
    await press(button("Toggle Sidebar"));
    await press(button("Help"));
    await press(page.getByRole("menuitem", { name: "Learn" }));
    await clear("learn");
    await press(button("Enlarge product preview"));
    await clear("learn-picture");
  });

  for (const [viewport, touch] of [[{ width: 390, height: 844 }, true], [{ width: 1280, height: 800 }, false]]) {
    await demo(viewport, touch, async ({ page, button, press, shot }) => {
      const git = button("Git");
      if (!(await git.isVisible())) await press(button("Session Controls"));
      await press(git);
      const file = page.locator('[title="src/reload.py"]');
      await file.waitFor();
      const stage = page.getByTitle("Stage file").first();
      // On a touch screen the row does not change under the finger: iOS holds a tap back when it does.
      assert.equal(await stage.isVisible(), touch, "the stage button before the pointer is on the row");
      await shot(`3478-changes-${viewport.width}`);
      if (!touch) {
        await file.hover();
        assert.equal(await stage.isVisible(), true, "the stage button on hover");
      }
      await press(file);
      await page.locator(".monaco-diff-editor").first().waitFor();
      assert.equal(await file.isVisible(), !touch, "the list of changes after the diff is open");
      await shot(`3478-diff-${viewport.width}`);
      console.log(`PASS: Git shows its changes and opens a diff with one press at ${viewport.width}px`);
    });
  }
} finally {
  await browser.close();
  server.close();
}
