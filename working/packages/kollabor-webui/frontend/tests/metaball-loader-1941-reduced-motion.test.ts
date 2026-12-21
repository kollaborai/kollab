import { describe, expect, it } from "vitest";
import { launchAcceptanceBrowser, openVite } from "./learn-browser-acceptance.mjs";

declare global {
  interface Window {
    __metaballDrawCount?: number;
  }
}

describe("MetaballLoader reduced motion", () => {
  it("stops an active WebGL animation when reduced motion is enabled", async () => {
    const { server, baseUrl } = await openVite({ optimizeDeps: { entries: ["tests/metaball-loader-1941.html"] } });
    let browser: Awaited<ReturnType<typeof launchAcceptanceBrowser>> | undefined;
    try {
      browser = await launchAcceptanceBrowser();
      const page = await browser.newPage();
      await page.addInitScript(() => {
        const canvasGetContext = HTMLCanvasElement.prototype.getContext;
        HTMLCanvasElement.prototype.getContext = function (type, ...args) {
          const context = canvasGetContext.call(this, type, ...args);
          if (type === "webgl" && context) {
            const drawArrays = context.drawArrays.bind(context);
            context.drawArrays = (...drawArgs) => {
              window.__metaballDrawCount = (window.__metaballDrawCount ?? 0) + 1;
              drawArrays(...drawArgs);
            };
          }
          return context;
        };
      });
      await page.goto(`${baseUrl}/tests/metaball-loader-1941.html`, { waitUntil: "domcontentloaded" });
      await page.locator('[aria-label="Loading workspace"] canvas').waitFor();
      await page.waitForFunction(() => (window.__metaballDrawCount ?? 0) >= 3);

      await page.emulateMedia({ reducedMotion: "reduce" });
      await page.evaluate(
        () =>
          new Promise<void>((resolve) =>
            requestAnimationFrame(() => requestAnimationFrame(() => resolve())),
          ),
      );
      const drawsAfterMotionChange = await page.evaluate(() => window.__metaballDrawCount ?? 0);
      await page.evaluate(
        () =>
          new Promise<void>((resolve) =>
            requestAnimationFrame(() => requestAnimationFrame(() => resolve())),
          ),
      );
      expect(await page.evaluate(() => window.__metaballDrawCount ?? 0)).toBe(drawsAfterMotionChange);
    } finally {
      await browser?.close();
      await server.close();
    }
  }, 60_000);
});
