// Browser proof for the cached-empty then found-models Add Provider flow (#2749).
// Run from the frontend: node tests/issue-2749-add-provider-cached-models.browser.mjs [output-folder]
// Pass an output folder to save the provider choice, connection result, and Default Profile screenshots.
// CHROME_PATH selects a browser; omitting the folder runs without taking screenshots.
import assert from "node:assert/strict";
import { mkdir, mkdtemp, rm } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { launchAcceptanceBrowser, openVite } from "./learn-browser-acceptance.mjs";

const outputDir = process.argv[2] ? path.resolve(process.argv[2]) : undefined;
const cacheRoot = await mkdtemp(path.join(os.tmpdir(), "kollab-issue-2749-vite-"));
const errors = [];
let server;
let browser;
try {
  if (outputDir) await mkdir(outputDir, { recursive: true });
  const vite = await openVite({
    cacheDir: path.join(cacheRoot, "cache"),
    configLoader: "runner",
    optimizeDeps: {
      entries: ["tests/acceptance/issue-2749-cached-models.fixture.tsx"],
      exclude: ["@aliimam/icons"],
    },
  });
  server = vite.server;
  browser = await launchAcceptanceBrowser();
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("console", (message) => { if (message.type() === "error" && !message.location().url?.endsWith("/@vite/client")) errors.push(message.text()); });
  const capture = async (name) => {
    if (outputDir) await page.screenshot({ path: path.join(outputDir, name), fullPage: true, animations: "disabled" });
  };

  await page.goto(`${vite.baseUrl}/tests/acceptance/issue-2749-cached-models.html`, { waitUntil: "domcontentloaded" });
  await page.getByRole("button", { name: /Codex/ }).waitFor();
  await capture("add-provider-codex-choice.png");
  await page.getByRole("button", { name: /Codex/ }).click();
  await page.getByRole("button", { name: "Next", exact: true }).click();
  await page.getByLabel("Name").fill("Runner");
  await page.getByRole("button", { name: "Next", exact: true }).click();
  await page.getByLabel("Command").fill("codex-acp");
  await page.getByRole("button", { name: "Check Connection", exact: true }).click();
  await page.getByText("ACP adapter connected.", { exact: true }).waitFor();
  await page.getByLabel("Discovered Models").getByText("gpt-next", { exact: true }).waitFor();
  await capture("add-provider-codex-connected.png");

  await page.getByRole("button", { name: "Add Provider", exact: true }).click();
  await page.getByRole("heading", { name: "Profiles", exact: true }).waitFor();
  await page.getByText("Default Profile: gpt-next", { exact: true }).waitFor();
  const proof = await page.evaluate(() => window.issue2749Proof);
  assert.equal(proof.catalogReads.length, 2);
  assert.deepEqual(proof.catalogReads, [
    { state: "cached-empty", models: [], more: false },
    { state: "found", models: ["gpt-next", "gpt-fast"], more: false },
  ]);
  assert.equal(proof.createdProfiles.length, 1);
  assert.equal(proof.createdProfiles[0].name, "Runner");
  assert.equal(proof.createdProfiles[0].provider, "acp");
  assert.equal(proof.createdProfiles[0].model, "gpt-next");
  assert.deepEqual(proof.createdProfiles[0].command, ["codex-acp"]);
  assert.deepEqual(proof.createdLoadouts, [{ name: "gpt-next", provider_profile: "Runner", model: "gpt-next" }]);
  assert.deepEqual(proof.jobs, [{ default: { use: "gpt-next" } }]);
  await capture("add-provider-first-profile-default.png");
  assert.deepEqual(errors, [], "browser reported a page or console error");
  console.log(`PASS #2749 cached-empty then found-models save creates and defaults gpt-next${outputDir ? "; three screenshots saved" : " (screenshots not requested)"}`);
} finally {
  await browser?.close();
  await server?.close();
  await rm(cacheRoot, { recursive: true, force: true });
}
