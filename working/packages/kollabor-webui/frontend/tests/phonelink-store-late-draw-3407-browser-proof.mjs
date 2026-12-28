// Run after `npm run build:store` with:
//   node tests/phonelink-store-late-draw-3407-browser-proof.mjs
// CHROME_PATH optionally selects a Chromium executable.
// The demo opens on a phone that is slow to draw the app: every step of the drawing starts 200 ms late (#3407).
import { readFile } from "node:fs/promises";
import { createServer } from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

const mobileRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../../../desktop/mobile");
const types = { ".css": "text/css", ".html": "text/html", ".js": "text/javascript", ".json": "application/json", ".png": "image/png" };
const server = createServer(async (request, response) => {
  const file = path.join(mobileRoot, new URL(request.url, "http://127.0.0.1").pathname);
  const body = await readFile(file).catch(() => null);
  response.writeHead(body ? 200 : 404, { "Content-Type": types[path.extname(file)] ?? "application/octet-stream" });
  response.end(body ?? undefined);
});
await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
const browser = await chromium.launch({
  ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}),
  args: process.platform === "linux" ? ["--no-sandbox"] : [],
});

try {
  const page = await browser.newPage({ viewport: { width: 390, height: 844 }, colorScheme: "dark" });
  // React starts each step of its work with a message to itself.
  await page.addInitScript(() => {
    const post = MessagePort.prototype.postMessage;
    MessagePort.prototype.postMessage = function (...args) {
      setTimeout(() => post.apply(this, args), 200);
    };
  });
  await page.goto(`http://127.0.0.1:${server.address().port}/index.html`);
  await page.getByRole("button", { name: "Try the Demo" }).click();
  await page.getByRole("textbox", { name: "Message input" }).waitFor({ timeout: 60_000 });
  console.log("phonelink-store-late-draw-3407 browser proof: PASS");
} finally {
  await browser.close();
  server.close();
}
