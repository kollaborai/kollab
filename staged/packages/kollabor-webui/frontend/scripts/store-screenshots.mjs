// Photographs the phone screens of a running Kollab and lays each one out as a store picture.
// scripts/store_shots/run.py starts that Kollab and runs this:
//   node scripts/store-screenshots.mjs <web UI address> <output folder>
import { mkdir, mkdtemp, readdir, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

import react from "@vitejs/plugin-react";
import { chromium } from "playwright-core";
import { createServer } from "vite";

import { refuse } from "./store-art/check-text.mjs";
import { BANNER, PICTURES } from "./store-art/pictures.mjs";

const [address, outDir] = process.argv.slice(2);
const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const art = path.join(frontend, "scripts/store-art");
const work = await mkdtemp(path.join(tmpdir(), "store-pictures-"));
const STORES = [
  { name: "app-store", width: 402, height: 874 }, // CSS pixels x 3 = 1206 x 2622, the size that Apple requires
  { name: "google-play", width: 360, height: 640 }, // 1080 x 1920
];
const browser = await chromium.launch({
  ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : { channel: "chrome" }),
  args: ["--use-angle=metal", "--enable-gpu", "--ignore-gpu-blocklist"], // the agents are drawn with WebGL
});
const watch = (page) => page.on("pageerror", (error) => console.warn("Page error:", error.message.split("\n")[0]));

/** Plays the story from team at work to finished page and returns a photo of each screen. */
async function photograph() {
  const photos = {};
  const context = await browser.newContext({
    viewport: { width: 393, height: 852 }, // an iPhone
    deviceScaleFactor: 1026 / 393, // the phone is 342 pixels wide in a 3x picture: one photo pixel per picture pixel
    isMobile: true,
    hasTouch: true,
    colorScheme: "dark",
    reducedMotion: "reduce", // the agents hold still with open eyes
    bypassCSP: true, // the web server's rule blocks the editor's workers (#3313); the phone app's own rule allows them
  });
  await context.addInitScript(() => {
    localStorage.setItem("kollab.setup-guide.v1", JSON.stringify({ step: "done", dismissed: true }));
    localStorage.setItem("kollab.whats-new.v1", JSON.stringify({ seenVersion: "9999.0.0" }));
  });
  const page = await context.newPage();
  watch(page);
  // The room the iPhone keeps for its clock and its home bar.
  const insets = { top: 59, topMax: 59, bottom: 34, bottomMax: 34 };
  await (await context.newCDPSession(page)).send("Emulation.setSafeAreaInsetsOverride", { insets });

  const button = (name) => page.getByRole("button", { name, exact: true }).first();
  const settle = () => page.waitForTimeout(2000); // sliding panels and the agents' poses
  const shoot = async (name) => {
    await settle();
    refuse(await page.locator("body").innerText());
    photos[name] = await page.screenshot();
    console.log("Photographed", name);
  };
  const openAgent = async (name) => {
    await button("Toggle Sidebar").click();
    await settle();
    await button(name).click();
    await settle();
  };
  const openTab = async (name) => {
    await button("Session Controls").click();
    await settle();
    await button(name).click();
    await settle();
  };
  const say = async (text) => {
    await page.getByRole("textbox", { name: "Message input" }).fill(text);
    await button("Send message").click();
  };
  const hear = (text) => page.getByText(text).last().waitFor({ timeout: 120_000 });

  const sketch = await browser.newPage({ viewport: { width: 1200, height: 900 } });
  await sketch.goto(`file://${path.join(art, "sketch.html")}`);
  const photo = { name: "sketch.jpg", mimeType: "image/jpeg", buffer: await sketch.screenshot({ type: "jpeg", quality: 85 }) };
  await sketch.close();

  await page.goto(address, { waitUntil: "load" });
  await openAgent("Koordinator");
  await openTab("New Chat"); // an empty chat, also when the pictures are taken again with --keep
  await button("Close").click();
  await settle();
  const [files] = await Promise.all([page.waitForEvent("filechooser"), button("Add Attachment").click()]);
  await files.setFiles(photo);
  await say("My sketch for the new menu page. Can you build it before lunch?");
  await hear("Ruby is next");
  await shoot("chat");
  const message = await page.getByText("My sketch for the new menu page").boundingBox();
  if (message.y < 100) throw new Error("The chat moved on before its picture was taken. Run it again.");
  await hear("Want me to publish it?");
  await button("Stop generating").waitFor({ state: "detached" }); // the turn is over
  await say("Yes please!");
  await hear("Enjoy your lunch");
  await button("Stop generating").waitFor({ state: "detached" }); // the turn is over
  await shoot("live");

  await openTab("Git");
  await button("Files sidebar").click();
  await page.getByText("styles.css").first().click();
  await page.getByText("aspect-ratio").first().waitFor();
  await button("Files sidebar").click();
  await shoot("git");

  await openTab("Terminal");
  for (const [command, end] of [["./check", "12 passed"], ["git log --oneline", "Open the bakery website"], ["./publish", "crumb.example"]]) {
    await page.locator(".xterm-screen").click();
    await page.keyboard.type(command);
    await page.keyboard.press("Enter");
    await hear(end);
  }
  await shoot("terminal");
  await openTab("Chat");

  for (const [agent, job] of [
    ["Lapis", "Build a page for birthday cakes. Keep going until it is done."],
    ["Amethyst", "Try three color ideas for the menu. Keep going until lunch."],
    ["Citrine", "Take new photos of all six pastries. Keep going until they look tasty."],
    ["Coral", "Write one line about every pastry. Keep going until you smile."],
  ]) {
    await openAgent(agent);
    await say(job);
    await button("Stop generating").waitFor();
  }
  await openTab("Terminal"); // an empty page beside the list
  await button("Toggle Sidebar").click();
  await shoot("team");
  await button("Citrine").click();
  await settle();
  await openTab("Chat");
  await button("Open Citrine Properties").click();
  await settle();
  await button("Appearance").click();
  await settle();
  await shoot("look");
  await context.close();
  return photos;
}

/** Lays every picture out for every store, from the photos. */
async function layOut(photos) {
  const server = await createServer({
    configFile: false,
    root: art,
    cacheDir: path.join(work, "vite"),
    logLevel: "warn",
    plugins: [react()],
    resolve: { alias: { "@": path.join(frontend, "src") } },
    define: { __KOLLAB_STORE_BUILD__: "true", __APP_VERSION__: '"0"' },
    server: { host: "127.0.0.1", port: 0, fs: { strict: false } },
  });
  await server.listen();
  const draw = async (store, scale, pictures) => {
    const page = await browser.newPage({ viewport: store, deviceScaleFactor: scale, reducedMotion: "reduce" });
    watch(page);
    await page.goto(server.resolvedUrls.local[0]);
    await page.waitForFunction(() => window.show);
    for (const [file, picture] of pictures) {
      const screen = `data:image/png;base64,${photos[picture.photo].toString("base64")}`;
      await page.evaluate(([one, image, name]) => window.show(one, image, name), [picture, screen, store.name]);
      await page.waitForTimeout(2000); // the agents take their poses
      refuse(await page.locator("body").innerText());
      await page.screenshot({ path: path.join(outDir, `${file}.png`) });
    }
    await page.close();
  };
  try {
    for (const store of STORES) {
      await draw(store, 3, PICTURES.map((picture, index) => [`${store.name}-${index + 1}-${picture.photo}`, picture]));
    }
    await draw({ name: "banner", width: 1024, height: 500 }, 1, [["google-play-banner", BANNER]]);
  } finally {
    await server.close();
  }
}

try {
  const photos = await photograph();
  await mkdir(outDir, { recursive: true });
  for (const file of await readdir(outDir)) if (/^(app-store|google-play)-\d/.test(file)) await rm(path.join(outDir, file));
  await layOut(photos);
  console.log(`Saved ${STORES.length * PICTURES.length} pictures and the banner in ${outDir}`);
} finally {
  await browser.close();
  await rm(work, { recursive: true, force: true });
}
