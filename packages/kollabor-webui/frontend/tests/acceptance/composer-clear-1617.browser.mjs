import assert from "node:assert/strict";
import { harnessRequests, openChatStoreHarness } from "./chat-store-browser.mjs";

const DRAFT = "kollab:webui:composer-draft:v1:acceptance:s1";
const harness = await openChatStoreHarness("chat-send-retry");
const { page } = harness;
try {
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
  assert.equal(await stored(), "slow success", "the saved draft is kept until the send is confirmed");
  await release(true);
  await page.waitForFunction((key) => localStorage.getItem(key) === null, DRAFT, { timeout: 3000 });
  await boxHolds("");

  await send("slow failure");
  await boxHolds("");
  await release(false);
  await boxHolds("slow failure");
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
  await page.waitForFunction(() => window.chatHarness.threadMounts === 2);
  await boxHolds("");
  await release(true);
  await page.waitForFunction((key) => localStorage.getItem(key) === null, DRAFT, { timeout: 3000 });
  await boxHolds("");
  console.log("PASS: the message box clears while a send is in flight and gets the text back if it fails.");
} finally {
  await harness.close();
}
