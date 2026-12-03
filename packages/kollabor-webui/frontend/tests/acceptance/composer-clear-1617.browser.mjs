import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { harnessRequests, openChatStoreHarness } from "./chat-store-browser.mjs";

const DRAFT = "kollab:webui:composer-draft:v1:acceptance:s1";
const outputDir = process.argv[2]
  ? path.resolve(process.argv[2])
  : fs.mkdtempSync(path.join(os.tmpdir(), "kollab-composer-clear-1617-"));
fs.mkdirSync(outputDir, { recursive: true });
// Simulate a prior React mount before the harness observes readiness. The
// readiness condition must accept any positive mount count.
const harness = await openChatStoreHarness("chat-send-retry", { search: "prior-thread-mount" });
const { page } = harness;
try {
  await page.waitForFunction(() => window.chatHarness.threadMounts === 2);
  assert.equal(await page.evaluate(() => window.chatHarness.threadMounts), 2,
    "the simulated prior mount and current thread mount are both counted before sending");
  const composer = page.getByRole("textbox", { name: "Message input" });
  const sendButton = page.getByRole("button", { name: "Send message" });
  const stored = () => page.evaluate((key) => localStorage.getItem(key), DRAFT);
  const release = (ok) => page.evaluate((answer) => window.chatHarness.release(answer), ok);
  const send = async (text) => {
    await composer.fill(text);
    await sendButton.click();
    await page.locator('[data-slot="aui_user-message-root"]').filter({ hasText: text }).waitFor();
  };
  const boxHolds = (text) => page.waitForFunction(
    (expected) => document.querySelector('[aria-label="Message input"]')?.value === expected,
    text,
    { timeout: 3000 },
  ).catch(async () => assert.fail(`message box holds ${JSON.stringify(await composer.inputValue())}, expected ${JSON.stringify(text)}`));

  await send("slow success");
  await boxHolds("");
  await page.screenshot({
    path: path.join(outputDir, "composer-clear-while-send-in-flight.png"),
    animations: "disabled",
  });
  assert.equal(await stored(), "slow success", "the saved draft is kept until the send is confirmed");
  await release(true);
  await page.waitForFunction((key) => localStorage.getItem(key) === null, DRAFT, { timeout: 3000 });
  await boxHolds("");

  await send("slow failure");
  await boxHolds("");
  await release(false);
  await boxHolds("slow failure");
  await page.getByText("Could not send this message.", { exact: false }).waitFor();
  await page.screenshot({
    path: path.join(outputDir, "composer-clear-restored-after-failed-send.png"),
    animations: "disabled",
  });
  await sendButton.click();
  await boxHolds("");
  const posts = (await harnessRequests(page)).filter((request) => request.body?.text === "slow failure");
  assert.equal(posts.length, 2);
  assert.equal(posts[0].body.id, posts[1].body.id, "a retry keeps the input id");

  await send("slow overtaken");
  await composer.fill("next message");
  await release(false);
  await page.getByText("Could not send this message.", { exact: false }).waitFor();
  await boxHolds("next message");

  await send("slow switch");
  await boxHolds("");
  await page.evaluate(() => window.chatHarness.remount());
  await page.waitForFunction(() => window.chatHarness.threadMounts === 3);
  await boxHolds("");
  await release(true);
  await page.waitForFunction((key) => localStorage.getItem(key) === null, DRAFT, { timeout: 3000 });
  await boxHolds("");
  await send("slow switch failure");
  await boxHolds("");
  await page.evaluate(() => window.chatHarness.remount());
  await page.waitForFunction(() => window.chatHarness.threadMounts === 4);
  await boxHolds("");
  await release(false);
  await boxHolds("slow switch failure");
  await page.getByText("Could not send this message.", { exact: false }).waitFor();
  await sendButton.click();
  await boxHolds("");
  const returned = (await harnessRequests(page)).filter((request) => request.body?.text === "slow switch failure");
  assert.equal(returned.length, 2);
  assert.equal(returned[0].body.id, returned[1].body.id, "a retry after a chat switch keeps the input id");

  await send("slow first concurrent");
  await boxHolds("");
  await page.evaluate(() => { window.firstConcurrentRelease = window.chatHarness.release; });
  await page.evaluate(() => window.chatHarness.remount());
  await page.waitForFunction(() => window.chatHarness.threadMounts === 5);
  await boxHolds("");
  await send("slow second concurrent");
  await boxHolds("");
  await page.evaluate(() => { window.secondConcurrentRelease = window.chatHarness.release; });
  await page.evaluate(() => window.firstConcurrentRelease(true));
  await page.waitForFunction(() => {
    const request = window.chatHarness.requests.find((item) => item.body?.text === "slow first concurrent");
    return request && window.chatHarness.acceptedInputIds.includes(request.body.id);
  });
  await page.evaluate(() => window.chatHarness.remount());
  await page.waitForFunction(() => window.chatHarness.threadMounts === 6);
  await boxHolds("");
  await page.evaluate(() => window.secondConcurrentRelease(true));
  await page.waitForFunction((key) => localStorage.getItem(key) === null, DRAFT, { timeout: 3000 });

  const thumbs = page.locator(".aui-composer-attachments img[alt='Attachment preview']");
  const thumbCount = (n) => page.waitForFunction(
    (expected) => document.querySelectorAll(".aui-composer-attachments img[alt='Attachment preview']").length === expected,
    n,
    { timeout: 3000 },
  ).catch(async () => assert.fail(`message box shows ${await thumbs.count()} images, expected ${n}`));
  const png = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhWMJjQAAAABJRU5ErkJggg==", "base64");
  await composer.fill("");
  const chooser = page.waitForEvent("filechooser");
  await page.getByRole("button", { name: "Add Attachment" }).click();
  await (await chooser).setFiles({ name: "shot.png", mimeType: "image/png", buffer: png });
  await thumbCount(1);
  await composer.press("End");
  await composer.pressSequentially(" slow image");
  const typed = await composer.inputValue();
  await sendButton.click();
  await boxHolds("");
  await thumbCount(0);
  await page.waitForFunction((text) => window.chatHarness.requests.some((request) => request.body?.text === text), typed);
  await release(false);
  await thumbCount(1);
  // The restore puts the image token on its own line, as a chat switch does.
  await boxHolds("[image1]\nslow image");
  await sendButton.click();
  await boxHolds("");
  await thumbCount(0);
  const images = (await harnessRequests(page)).filter((request) => request.body?.text === typed);
  assert.equal(images.length, 2, "the restored image draft sends again");
  assert.equal(images[0].body.id, images[1].body.id, "an image retry keeps the input id");
  console.log("PASS: prior-mount readiness and composer clear/restore; captured in-flight clear and failed-send restore states.");
} finally {
  await harness.close();
}
