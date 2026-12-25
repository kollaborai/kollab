import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";
import { makeFixtures, openPage, openVite } from "./learn-browser-acceptance.mjs";

const { chromium } = createRequire(new URL("../package.json", import.meta.url))("playwright-core");

test("a selected session with a stopped local agent can still open Gem Studio", async () => {
  const session = {
    session_id: "stopped-agent-review",
    name: "Stopped agent",
    agent: "coder",
    identity: "local-coder",
    profile: "default",
    workspace: "/demo",
    external: false,
  };
  const { server, baseUrl } = await openVite();
  const browser = await chromium.launch({ headless: true, args: ["--no-sandbox"] });
  let view: Awaited<ReturnType<typeof openPage>> | undefined;
  try {
    view = await openPage(
      browser,
      baseUrl,
      makeFixtures({ sessions: [session], liveAgents: [], history: [] }),
      { viewport: { width: 1280, height: 900 } },
    );
    await view.page.goto(baseUrl, { waitUntil: "domcontentloaded", timeout: 120_000 });
    const stoppedSession = view.page.locator('button[title*="Stopped agent"]').last();
    await stoppedSession.waitFor({ state: "visible", timeout: 180_000 });
    assert.equal(await stoppedSession.getAttribute("data-active"), "true", "the only fixture session is already selected");
    await view.page.getByRole("textbox", { name: "Message input" }).waitFor({ state: "visible" });
    await view.page.locator('[data-sidebar="footer-actions"] button[aria-label="Settings"]').click();
    const agentSettings = view.page
      .getByRole("group", { name: "Settings scope" })
      .getByRole("button", { name: "Agent Settings", exact: true });
    await agentSettings.waitFor({ state: "visible" });
    await agentSettings.focus();
    await view.page.keyboard.press("Enter");

    const openStudio = view.page.getByRole("button", { name: "Open Gem Studio", exact: true });
    assert.equal(await openStudio.count(), 1, "Agent Settings must offer Gem Studio when Appearance is unavailable");
    await openStudio.click();
    const studio = view.page.getByRole("dialog", { name: "Gem Studio" });
    await studio.waitFor({ state: "visible" });
    await studio.getByRole("navigation", { name: "Gems" }).waitFor({ state: "visible" });
    await studio.getByText("Season · All Gems", { exact: true }).waitFor({ state: "visible" });
  } finally {
    await view?.context.close();
    await browser.close();
    await server.close();
  }
}, { timeout: 300_000 });
