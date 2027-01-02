// Phone Add Provider: the connection description remains visible with an install result.
// Run from the frontend: node tests/issue-3876-provider-description.browser.mjs [screenshot-folder]
// Uses the existing fixture and a simulated missing OpenCode command; no engine is needed.
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import path from "node:path";
import { launchAcceptanceBrowser, openVite } from "./learn-browser-acceptance.mjs";

const screenshots = process.argv[2];
const vite = await openVite({
  configLoader: "runner",
  plugins: [{
    name: "missing-opencode-3876",
    enforce: "pre",
    transform(code, id) {
      if (id.includes("add-provider-harnesses-2345.fixture.tsx")) {
        return code.replace('success: true, message: "Connected", models: ["llama-3.3-70b-versatile", "qwen3-32b"]', 'success: false, message: "Command not found", models: [], install_command: "install opencode"');
      }
    },
  }],
});
const browser = await launchAcceptanceBrowser();
try {
  const page = await browser.newPage({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  await page.goto(`${vite.baseUrl}/tests/acceptance/add-provider-harnesses-2345.html`);
  await page.evaluate(() => document.documentElement.classList.add("dark"));
  await page.getByRole("button", { name: /OpenCode/ }).click();
  await page.getByRole("button", { name: "Next" }).click();
  await page.getByRole("button", { name: "Next" }).click();
  await page.getByRole("button", { name: "Check Connection" }).click();
  await page.getByLabel("Install Command").waitFor();
  if (screenshots) {
    await mkdir(screenshots, { recursive: true });
    await page.screenshot({ path: path.join(screenshots, "opencode-phone-dark.png"), animations: "disabled" });
  }
  const visible = await page.getByText("Harness · Agent app started over ACP. It brings its own tools and sign-in.").evaluate((description) => {
    const box = description.getBoundingClientRect();
    for (let parent = description.parentElement; parent; parent = parent.parentElement) {
      const style = getComputedStyle(parent);
      if (/(auto|hidden|scroll|clip)/.test(`${style.overflow} ${style.overflowY}`)) {
        const bounds = parent.getBoundingClientRect();
        if (box.top < bounds.top || box.bottom > bounds.bottom) return false;
      }
    }
    return box.top >= 0 && box.bottom <= innerHeight;
  });
  assert.ok(visible, "connection description is clipped when the install result appears");
  console.log("PASS phone connection description remains visible with install result");
} finally {
  await browser.close();
  await vite.server.close();
}
