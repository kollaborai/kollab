// Run from the frontend: node tests/issue-3533-android-photo.browser-proof.mjs <output folder>
// The Android app's message box: the paperclip asks for a photo from the library or from the camera, and the photo lands above the text (#3533).
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import path from "node:path";
import { openChatStoreHarness } from "./acceptance/chat-store-browser.mjs";

process.env.KOLLAB_STORE_BUILD = "1"; // vite.config.ts builds the page of the phone app
const output = path.resolve(process.argv[2] ?? "android-photo-proof");
mkdirSync(output, { recursive: true });
const userAgent = "Mozilla/5.0 (Linux; Android 16; Pixel 9) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/140.0.0.0 Mobile Safari/537.36";

for (const [width, height] of [[390, 844], [820, 1180]]) {
  const { page, close } = await openChatStoreHarness("live-pending-input", {
    readyTimeoutMs: 120_000, navigationTimeoutMs: 120_000, colorScheme: "dark", viewport: { width, height }, hasTouch: true, isMobile: true, userAgent,
  });
  const shot = (name) => page.screenshot({ path: path.join(output, `${name}-${width}.png`), animations: "disabled" });
  try {
    await page.evaluate(() => document.documentElement.classList.add("dark"));
    const paperclip = page.getByRole("button", { name: "Add attachment" });
    await paperclip.tap();
    await page.getByRole("menuitem", { name: "Photo Library" }).waitFor();
    await shot("android-photo-menu");

    const photo = Buffer.from(await page.evaluate(() => {
      const canvas = Object.assign(document.createElement("canvas"), { width: 900, height: 1200 }), drawing = canvas.getContext("2d");
      for (const [color, x, y, w, h] of [["#8fb4d9", 0, 0, 900, 700], ["#4d6b3a", 0, 700, 900, 500], ["#b5533c", 260, 420, 380, 420], ["#f1e3c4", 400, 620, 100, 220]])
        Object.assign(drawing, { fillStyle: color }).fillRect(x, y, w, h);
      return canvas.toDataURL("image/jpeg", 0.9).split(",")[1];
    }), "base64");
    const opened = page.waitForEvent("filechooser");
    await page.getByRole("menuitem", { name: "Take Photo" }).tap();
    const camera = await opened;
    assert.equal(await camera.element().getAttribute("capture"), "environment", "Take Photo must open the camera at the back");
    await camera.setFiles({ name: "photo.jpg", mimeType: "image/jpeg", buffer: photo });
    await page.locator(".aui-attachment-tile img").waitFor();
    await page.getByRole("menu").waitFor({ state: "detached" });
    await page.waitForTimeout(500);
    assert.equal(await page.getByRole("tooltip").count(), 0, "a hover text lies over the photo");
    await shot("android-photo-taken");
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
  } finally {
    await close();
  }
}
console.log("issue-3533-android-photo browser proof: PASS");
