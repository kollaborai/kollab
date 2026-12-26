import assert from "node:assert/strict";
import { mkdtempSync, rmSync } from "node:fs";
import { createRequire } from "node:module";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createServer } from "vite";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE_PATH ?? "playwright-core");
const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");

export async function openChatStoreHarness(fixture, options = {}) {
  const { waitForOptimizer = true, ...pageOptions } = options;
  const cacheDir = mkdtempSync(path.join(os.tmpdir(), "kollab-chat-store-vite-"));
  let vite;
  let browser;
  const closeVite = async () => {
    try {
      await vite?.close();
    } finally {
      rmSync(cacheDir, { recursive: true, force: true });
    }
  };
  const openPage = async (pageOptions) => {
    const {
      search,
      expectedConnection = "live",
      waitForComposer = true,
      readyTimeoutMs = 30_000,
      navigationTimeoutMs = 30_000,
      ...contextOptions
    } = pageOptions;
    const page = await browser.newPage(contextOptions);
    const pageErrors = [];
    page.on("pageerror", (error) => pageErrors.push(error.message));
    page.setDefaultTimeout(readyTimeoutMs);
    const suffix = search ? `?${search}` : "";
    await page.goto(`http://127.0.0.1:${address.port}/tests/acceptance/${fixture}.html${suffix}`, {
      waitUntil: "commit",
      timeout: navigationTimeoutMs,
    });
    try {
      await page.waitForFunction(
        (expected) => document.getElementById("connection")?.textContent === expected,
        expectedConnection,
      );
    } catch (error) {
      const connection = await page.locator("#connection").textContent().catch(() => null);
      if (connection === null) {
        await page.goto(`http://127.0.0.1:${address.port}/tests/acceptance/${fixture}.html${suffix}`, {
          waitUntil: "commit",
          timeout: navigationTimeoutMs,
        });
        await page.waitForFunction(
          (expected) => document.getElementById("connection")?.textContent === expected,
          expectedConnection,
        );
      } else {
        throw new Error(
          `${error instanceof Error ? error.message : String(error)}; ` +
            `connection=${connection ?? "missing"}; page errors=${pageErrors.join(" | ") || "none"}`,
        );
      }
    }
    if (waitForComposer) await page.getByRole("textbox", { name: "Message input" }).waitFor();
    await page.waitForFunction(() => (window.chatHarness?.threadMounts ?? 0) >= 1);
    return { page, pageErrors };
  };
  let address;
  try {
    vite = await createServer({
      root: frontendRoot,
      configFile: path.join(frontendRoot, "vite.config.ts"),
      // Avoid writing Vite's bundled config beside the linked node_modules.
      configLoader: "runner",
      // Keep dependency optimizer writes outside the linked node_modules too.
      cacheDir,
      // Scan the fixture's imports up front; some acceptance fixtures bypass the app entrypoint.
      optimizeDeps: { entries: [`tests/acceptance/${fixture}.html`] },
      clearScreen: false,
      logLevel: "error",
      server: { host: "127.0.0.1", port: 0, strictPort: false },
    });
    await vite.listen();
    if (waitForOptimizer) await vite.environments.client.depsOptimizer?.scanProcessing;
    address = vite.httpServer?.address();
    assert.ok(address && typeof address !== "string", "Vite did not bind a local port");
    browser = await chromium.launch({
      headless: true,
      executablePath: process.env.CHROME_PATH ?? chromium.executablePath(),
    });
    const opened = await openPage(pageOptions);
    return {
      ...opened,
      newPage: openPage,
      async close() {
        try {
          await browser?.close();
        } finally {
          await closeVite();
        }
      },
    };
  } catch (error) {
    try {
      await browser?.close();
    } finally {
      await closeVite();
    }
    throw error;
  }
}

export const row = ({ id, kind, role, text, turnId = null, status = "complete" }) => ({
  id,
  seq: 0,
  kind,
  role,
  turn_id: turnId,
  status,
  parts: text === undefined ? [] : [{ type: "text", text }],
  created_at: "2026-11-25T00:00:00.000Z",
});

export function publish(page, type, data) {
  return page.evaluate(({ eventType, eventData }) => window.chatHarness.publish(eventType, eventData), {
    eventType: type,
    eventData: data,
  });
}

export async function harnessValue(page, id) {
  return page.locator(`#${id}`).textContent();
}

export async function waitForHarnessValue(page, id, expected) {
  await page.waitForFunction(({ probeId, value }) => document.getElementById(probeId)?.textContent === value, {
    probeId: id,
    value: expected,
  });
}

export async function harnessRequests(page) {
  return page.evaluate(() => window.chatHarness.requests);
}
