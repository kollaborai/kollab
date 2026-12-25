// Run after `npm run build:store` with:
//   node tests/phonelink-store-app-2147-browser-proof.mjs <screenshot-directory>
// CHROME_PATH optionally selects a Chromium executable.
// Serves the generated Tauri frontend locally, starts it through its real mobile
// entry point, and captures the bundled app with an offline paired computer.
import assert from "node:assert/strict";
import { access, mkdir, readFile } from "node:fs/promises";
import { createServer } from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { chromium } from "playwright-core";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(frontendRoot, "../../..");
const mobileRoot = path.join(repoRoot, "desktop/mobile");
const screenshotDir = path.resolve(
  process.argv[2] ?? path.join(frontendRoot, "dist/phonelink-store-2147-proof"),
);

for (const asset of [
  "loader.js",
  "dist/phonelink/app/phone-app.js",
  "dist/phonelink/app/phone-app.css",
]) {
  await access(path.join(mobileRoot, asset));
}

const contentTypes = new Map([
  [".css", "text/css; charset=utf-8"],
  [".html", "text/html; charset=utf-8"],
  [".js", "text/javascript; charset=utf-8"],
  [".json", "application/json; charset=utf-8"],
  [".png", "image/png"],
  [".svg", "image/svg+xml"],
  [".webmanifest", "application/manifest+json; charset=utf-8"],
  [".webp", "image/webp"],
  [".woff", "font/woff"],
  [".woff2", "font/woff2"],
]);
const server = createServer(async (request, response) => {
  if (request.method !== "GET" && request.method !== "HEAD") {
    response.writeHead(405).end();
    return;
  }
  let pathname;
  try {
    pathname = decodeURIComponent(new URL(request.url ?? "/", "http://127.0.0.1").pathname);
  } catch {
    response.writeHead(400).end();
    return;
  }
  const requested = pathname === "/" ? "/index.html" : pathname;
  const file = path.resolve(mobileRoot, `.${requested}`);
  if (file !== mobileRoot && !file.startsWith(`${mobileRoot}${path.sep}`)) {
    response.writeHead(403).end();
    return;
  }
  try {
    const body = await readFile(file);
    response.writeHead(200, {
      "Content-Length": String(body.byteLength),
      "Content-Type": contentTypes.get(path.extname(file)) ?? "application/octet-stream",
    });
    response.end(request.method === "HEAD" ? undefined : body);
  } catch {
    response.writeHead(404).end();
  }
});
let browser;

try {
  await mkdir(screenshotDir, { recursive: true });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const address = server.address();
  assert.ok(address && typeof address !== "string", "Static server did not bind a local port");
  browser = await chromium.launch({
    ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}),
    args: process.platform === "linux" ? ["--no-sandbox"] : [],
  });

  const groups = [
    {
      hasTouch: false,
      captures: [
        { label: "desktop", width: 1280, height: 900 },
        { label: "820", width: 820, height: 1180 },
      ],
    },
    {
      hasTouch: true,
      captures: [{ label: "390", width: 390, height: 844 }],
    },
  ];
  for (const group of groups) {
    const firstCapture = group.captures[0];
    const context = await browser.newContext({
      viewport: { width: firstCapture.width, height: firstCapture.height },
      colorScheme: "dark",
      hasTouch: group.hasTouch,
    });
    try {
      await context.addInitScript(() => {
        localStorage.setItem("kollab.phone.directory", "https://computer.test/relay/v1/phone/");
        localStorage.setItem("kollab.phonelink.identity.v1", JSON.stringify({
          id: "1".repeat(32),
          room: "2".repeat(64),
          host: "6e7a1cdd29b0b78fd13af4c5598feff4ef2a97166e3ca6f2e4fbfccd80505bf1",
          seed: "4".repeat(64),
          expires: 4102444800,
          approved: true,
        }));
      });
      const page = await context.newPage();
      const pageErrors = [];
      page.on("pageerror", (error) => pageErrors.push(error.message));
      await page.goto(`http://127.0.0.1:${address.port}/index.html`, { waitUntil: "load" });

      let offlineScreenRendered = true;
      try {
        await page.waitForFunction(
          () => document.querySelector("#kollab-phone-shell")?.innerText.includes("Can't reach 127.0.0.1."),
          null,
          { timeout: 30000 },
        );
      } catch {
        offlineScreenRendered = false;
      }
      for (const capture of group.captures) {
        await page.setViewportSize({ width: capture.width, height: capture.height });
        for (const theme of ["dark", "light"]) {
          await page.emulateMedia({ colorScheme: theme });
          const root = await page.locator("#root").evaluate((element) => ({
            children: element.childElementCount,
            text: element.innerText.trim(),
            bounds: element.getBoundingClientRect().toJSON(),
          }));
          const offlineScreen = await page.locator("#kollab-phone-shell").evaluate((element) => ({
            children: element.childElementCount,
            text: element.innerText.trim(),
            bounds: element.getBoundingClientRect().toJSON(),
            visible: [...element.querySelectorAll("*")].some((child) => {
              if (!child.textContent.includes("Can't reach 127.0.0.1.")) return false;
              const bounds = child.getBoundingClientRect();
              for (let current = child; current && current !== element.parentElement; current = current.parentElement) {
                const style = getComputedStyle(current);
                if (style.display === "none" || style.visibility === "hidden" || style.opacity === "0") return false;
              }
              return bounds.width > 0 && bounds.height > 0;
            }),
          }));
          const key = `store-phone-${capture.label}-${theme}`;
          await page.screenshot({ path: path.join(screenshotDir, `${key}.png`), animations: "disabled" });
          assert.ok(
            offlineScreenRendered && root.children === 0 && offlineScreen.visible &&
              offlineScreen.bounds.width > 0 && offlineScreen.bounds.height > 0 &&
              !/invalid key|couldn't check for updates/i.test(`${root.text}\n${offlineScreen.text}`),
            `${key}: store app did not show one clear offline screen; root=${JSON.stringify(root)}; offlineScreen=${JSON.stringify(offlineScreen)}; pageErrors=${JSON.stringify(pageErrors)}`,
          );
          assert.deepEqual(pageErrors, [], `${key}: bundled phone app raised a page error`);
          console.log(`PASS ${key}: store app rendered its offline screen without mounting the session UI.`);
        }
      }
    } finally {
      await context.close();
    }
  }
} finally {
  await browser?.close();
  await new Promise((resolve, reject) =>
    server.close((error) => (error ? reject(error) : resolve())),
  );
}
