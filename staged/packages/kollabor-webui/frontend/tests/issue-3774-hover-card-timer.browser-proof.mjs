// Build first: npm run build
// Run: node tests/issue-3774-hover-card-timer.browser-proof.mjs <output folder>
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import os from "node:os";
import path from "node:path";

import { launchAcceptanceBrowser, makeFixtures, openPage, openVite } from "./learn-browser-acceptance.mjs";

const screenshotDir = path.resolve(process.argv[2] ?? path.join(os.tmpdir(), "kollab-issue-3774-hover-card-timer"));
mkdirSync(screenshotDir, { recursive: true });

async function prove(kind, browser, baseUrl) {
  const view = await openPage(browser, baseUrl, makeFixtures({ sessions: [] }), {
    viewport: { width: 1440, height: 900 },
  });
  try {
    await view.page.goto(baseUrl, { waitUntil: "domcontentloaded" });
    await view.page.locator("#root").waitFor({ state: "attached" });
    await view.page.clock.install();

    await view.page.evaluate(async (fixtureKind) => {
      const { mountHoverCardTimerFixture } = await import("/tests/issue-3774-hover-card-timer-browser-fixture.tsx");
      const host = document.createElement("div");
      host.dataset.hoverCardTimerProof = fixtureKind;
      document.body.append(host);
      globalThis.__hoverCardTimerProofCallbackCount = 0;
      const root = mountHoverCardTimerFixture(fixtureKind, host);
      Object.assign(globalThis, { __hoverCardTimerProofRoot: root });

      let resolveTimer;
      const timerFiredAfterUnmount = new Promise((resolve) => { resolveTimer = resolve; });
      const originalSetTimeout = window.setTimeout;
      const originalClearTimeout = window.clearTimeout;
      const trackedTimers = new Set();
      const stats = { scheduled: 0, cancelled: 0, firedAfterUnmount: 0 };
      let measuring = false;

      window.setTimeout = function (callback, delay, ...args) {
        if (!measuring || delay !== 220 || typeof callback !== "function") {
          return originalSetTimeout.call(window, callback, delay, ...args);
        }
        stats.scheduled += 1;
        let timer;
        timer = originalSetTimeout.call(window, (...callbackArgs) => {
          trackedTimers.delete(timer);
          if (globalThis.__hoverCardTimerProofUnmounted) {
            stats.firedAfterUnmount += 1;
            resolveTimer();
          }
          callback(...callbackArgs);
        }, delay, ...args);
        trackedTimers.add(timer);
        return timer;
      };
      window.clearTimeout = function (timer) {
        if (trackedTimers.delete(timer)) stats.cancelled += 1;
        return originalClearTimeout.call(window, timer);
      };

      Object.assign(globalThis, {
        __hoverCardTimerProofStats: stats,
        __hoverCardTimerProofWait: timerFiredAfterUnmount,
        __hoverCardTimerProofMeasure: () => { measuring = true; },
      });
    }, kind);

    const trigger = kind === "menu"
      ? view.page.locator("[data-hover-card-timer-proof='menu'] [data-proof-trigger]")
      : view.page.locator("[data-hover-card-timer-proof='clamp'] [data-full-text]");
    const hookGuardTrigger = view.page.locator("[data-hover-card-timer-proof] [data-hook-guard-trigger]");
    await trigger.waitFor({ state: "attached" });
    await hookGuardTrigger.waitFor({ state: "attached" });
    await view.page.evaluate(() => globalThis.__hoverCardTimerProofMeasure());
    await trigger.dispatchEvent("focusin", { bubbles: true });
    await trigger.dispatchEvent("focusin", { bubbles: true });
    await hookGuardTrigger.dispatchEvent("focusin", { bubbles: true });
    await hookGuardTrigger.dispatchEvent("focusin", { bubbles: true });
    await view.page.evaluate(() => {
      globalThis.__hoverCardTimerProofUnmounted = true;
      globalThis.__hoverCardTimerProofRoot.unmount();
    });
    await view.page.clock.fastForward(1000);
    await view.page.evaluate(() => globalThis.__hoverCardTimerProofWait);

    const stats = await view.page.evaluate(() => ({
      ...globalThis.__hoverCardTimerProofStats,
      callbackInvocations: globalThis.__hoverCardTimerProofCallbackCount,
    }));
    assert.deepEqual(stats, { scheduled: 4, cancelled: 2, firedAfterUnmount: 2, callbackInvocations: 0 }, `${kind}: expected each Radix timer pair to leave one ignored timer`);

    await view.page.evaluate(({ fixtureKind, result }) => {
      const caption = document.createElement("pre");
      caption.dataset.hoverCardTimerProofResult = fixtureKind;
      caption.textContent = `${fixtureKind}: repeated focus; both components unmounted; ${result.firedAfterUnmount} timers fired afterward; hook callbacks ${result.callbackInvocations}`;
      caption.style.cssText = "position:fixed;inset:1rem auto auto 1rem;z-index:99999;margin:0;padding:1rem;background:#fff;color:#111;font:16px/1.5 monospace;border:1px solid #111";
      document.body.append(caption);
    }, { fixtureKind: kind, result: stats });
    await view.page.screenshot({
      path: path.join(screenshotDir, `issue-3774-hover-card-timer-${kind}.png`),
      fullPage: true,
      animations: "disabled",
    });
    assert.deepEqual(view.pageErrors, [], `${kind}: browser errors after the surviving timer fired`);
    console.log(`PASS ${kind}: repeated focus, unmount, surviving timer, and screenshot captured`);
  } finally {
    await view.context.close();
  }
}

async function main() {
  const { server, baseUrl } = await openVite();
  let browser;
  try {
    browser = await launchAcceptanceBrowser();
    await prove("menu", browser, baseUrl);
    await prove("clamp", browser, baseUrl);
  } finally {
    await browser?.close();
    await server.close();
  }
}

main().catch((error) => {
  console.error(error.stack ?? error);
  process.exitCode = 1;
});
