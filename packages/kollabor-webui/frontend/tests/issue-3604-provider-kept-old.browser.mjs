// Settings > Providers after a change that the project folder's own settings did not take (#3604): one line says so,
// with the file behind it. It is in view and inside the page at 390, 820 and 1280px, in both themes.
// Run from the frontend: node tests/issue-3604-provider-kept-old.browser.mjs [screenshot-folder]
// Uses the existing fixture with made-up answers; no engine is needed.
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import path from "node:path";
import { launchAcceptanceBrowser, openVite } from "./learn-browser-acceptance.mjs";

const screenshots = process.argv[2];
const file = "/home/you/work/a-project-folder-with-a-rather-long-name/.kollab/config.json";
const vite = await openVite({
  configLoader: "runner",
  plugins: [{
    name: "folder-kept-old-3604",
    enforce: "pre",
    transform(code, id) {
      if (!id.includes("model-visibility-2343.fixture.tsx")) return;
      const changed = code.replace("return profile; },", `return { ...profile, folder_kept_old: ${JSON.stringify(file)} }; },`);
      assert.notEqual(changed, code, "the fixture's answer to a saved provider was not found");
      return changed;
    },
  }],
});
const browser = await launchAcceptanceBrowser();
try {
  if (screenshots) await mkdir(screenshots, { recursive: true });
  for (const width of [390, 820, 1280]) {
    const page = await browser.newPage({ viewport: { width, height: 844 }, isMobile: width === 390, hasTouch: width === 390 });
    page.setDefaultTimeout(120_000);  // the first compile of the page is slow on a busy computer
    for (const theme of ["dark", "light"]) {
      const where = `${theme} ${width}px`;
      await page.goto(`${vite.baseUrl}/tests/acceptance/model-visibility-2343.html?view=providers`);
      await page.evaluate((mode) => document.documentElement.classList.toggle("dark", mode === "dark"), theme);
      await page.getByRole("button", { name: "Local Models" }).first().click();
      await page.getByRole("button", { name: "Edit" }).first().click();
      await page.getByRole("button", { name: "Next" }).click();
      await page.getByRole("button", { name: "Save Provider" }).click();
      const line = page.getByText(`Saved. This folder keeps its older settings for Local Models. ${file}`);
      await line.waitFor();
      await page.getByRole("dialog").waitFor({ state: "detached" });
      const box = await line.boundingBox();
      assert.ok(box.x >= 0 && box.x + box.width <= width && box.y >= 0 && box.y + box.height <= 844, `the line is out of view at ${where}`);
      const wide = await line.evaluate((element) => [element.scrollWidth - element.clientWidth, document.documentElement.scrollWidth - innerWidth]);
      assert.ok(Math.max(...wide) <= 0, `the path leaves the page at ${where}`);
      if (screenshots) await page.screenshot({ path: path.join(screenshots, `kept-old-${theme}-${width}.png`), animations: "disabled" });
    }
    await page.close();
  }
  console.log("PASS the folder that keeps older settings is named at 390, 820 and 1280px in both themes");
} finally {
  await browser.close();
  await vite.server.close();
}
