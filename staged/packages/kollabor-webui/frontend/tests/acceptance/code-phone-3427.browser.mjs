// The Code and Git pages on a phone and on a tablet (#3427, #3425, #3122), with a made-up folder and no engine.
//   node tests/acceptance/code-phone-3427.browser.mjs [output folder for pictures]
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import path from "node:path";
import { devices } from "playwright-core";
import { launchAcceptanceBrowser, openVite } from "../learn-browser-acceptance.mjs";

const out = process.argv[2] ?? process.env.KOLLAB_BROWSER_ARTIFACT_DIR;
if (out) await mkdir(out, { recursive: true });
const { server, baseUrl } = await openVite();
const browser = await launchAcceptanceBrowser();

// Safari's name and a touch screen are what Monaco takes for an iPhone or iPad. Chromium draws the page.
async function open(mode, device, width, height) {
  const { userAgent, isMobile, hasTouch } = devices[device];
  const context = await browser.newContext({ viewport: { width, height }, userAgent, isMobile, hasTouch });
  const page = await context.newPage();
  page.setDefaultTimeout(120_000); // for every wait and click: it only ends a hang
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto(`${baseUrl}/tests/acceptance/code-phone-3427.html?mode=${mode}`, { waitUntil: "commit" });
  const shot = async (name) => { if (out) await page.screenshot({ path: path.join(out, `${mode}-${name}-${width}.png`) }); };
  return { page, shot, close: async () => { await context.close(); assert.deepEqual(errors, []); } };
}

try {
  for (const mode of ["code", "git"]) {
    const texts = ["select a file to open", "quick open", "split"];
    const phone = await open(mode, "iPhone 13", 390, 844);
    if (mode === "git") { // Git opens with its list of changes (#3478).
      await phone.page.getByText("app.ts", { exact: true }).first().waitFor();
      await phone.page.getByRole("button", { name: "Files sidebar" }).click();
    }
    const hint = phone.page.getByText(texts[0], { exact: true });
    await hint.waitFor();
    const box = await hint.boundingBox();
    assert.ok(Math.abs(box.x + box.width / 2 - 195) <= 1, `${mode}: the text is centered with the list closed`);
    await phone.shot("list-closed");

    await phone.page.getByRole("button", { name: "Files sidebar" }).click();
    await phone.page.getByText("app.ts", { exact: true }).first().waitFor();
    await phone.shot("list-open");
    for (const text of texts) {
      assert.equal(await phone.page.getByText(text, { exact: true }).isVisible(), false, `${mode}: "${text}" shows beside the open list`);
    }
    await phone.page.getByRole("button", { name: "Files sidebar" }).click();
    await hint.waitFor();
    await phone.close();

    const tablet = await open(mode, "iPad (gen 7)", 820, 1180);
    await tablet.page.getByText(texts[0], { exact: true }).waitFor();
    await tablet.shot("list-beside");
    await tablet.close();
  }

  for (const [device, width, height] of [["iPhone 13", 390, 844], ["iPad (gen 7)", 820, 1180]]) {
    const { page, shot, close } = await open("code", device, width, height);
    if (width < 640) await page.getByRole("button", { name: "Files sidebar" }).click();
    await page.getByText("app.ts", { exact: true }).click();
    await page.getByText("line0").first().waitFor();
    // Monaco adds its keyboard picture some seconds after the editor.
    const picture = page.locator(".iPadShowKeyboard");
    await picture.waitFor({ state: "attached" });
    await shot("editor");
    assert.equal(await picture.isVisible(), false, `${device}: a keyboard picture covers the text`);
    assert.equal(await page.evaluate(() => document.activeElement?.closest(".monaco-editor") !== null && document.activeElement !== document.body), false);
    await page.getByText("line5").first().tap();
    assert.ok(await page.evaluate(() => document.activeElement?.matches(".monaco-editor textarea.inputarea, .monaco-editor .native-edit-context")), `${device}: a tap on the text is where typing goes`);
    await close();
  }
  console.log("PASS");
} finally {
  await browser.close();
  await server.close();
}
