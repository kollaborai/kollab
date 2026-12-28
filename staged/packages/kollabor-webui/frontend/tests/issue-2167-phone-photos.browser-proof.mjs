// Run from the frontend: node tests/issue-2167-phone-photos.browser-proof.mjs <output folder>
// Attaches real files in the phone app's page and checks what is sent: a rotated camera photo, a small picture and a GIF that is too large.
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import path from "node:path";
import { harnessRequests, openChatStoreHarness } from "./acceptance/chat-store-browser.mjs";

const output = path.resolve(process.argv[2] ?? "phone-photos-proof");
mkdirSync(output, { recursive: true });
const harness = await openChatStoreHarness("live-pending-input", { readyTimeoutMs: 120_000, navigationTimeoutMs: 120_000 });
const { page } = harness;

/** A JPEG as a camera writes it: stored sideways, with the EXIF flag that turns it upright. */
function turned(jpeg) {
  const tiff = Buffer.from("49492a0008000000" + "0100" + "1201" + "0300" + "01000000" + "06000000" + "00000000", "hex");
  const body = Buffer.concat([Buffer.from("Exif\0\0", "latin1"), tiff]);
  const head = Buffer.from([0xff, 0xe1, 0, 0]);
  head.writeUInt16BE(body.length + 2, 2);
  return Buffer.concat([jpeg.subarray(0, 2), head, body, jpeg.subarray(2)]);
}
/** A photo with a grainy sky above and a dark ground below, so that its size and its direction are like a real one's. */
const photo = async (width, height, grain) => Buffer.from(await page.evaluate(async ([w, h, noise]) => {
  const canvas = Object.assign(document.createElement("canvas"), { width: w, height: h });
  const drawing = canvas.getContext("2d");
  const pixels = drawing.createImageData(w, h);
  for (let i = 0; i < pixels.data.length; i += 4) {
    const sky = i < pixels.data.length / 2, n = (Math.random() - 0.5) * noise;
    pixels.data.set([(sky ? 120 : 60) + n, (sky ? 170 : 90) + n, (sky ? 230 : 50) + n, 255], i);
  }
  drawing.putImageData(pixels, 0, 0);
  return canvas.toDataURL("image/jpeg", 0.95).split(",")[1];
}, [width, height, grain]), "base64");
const attach = async (name, mimeType, buffer) => {
  const chooser = page.waitForEvent("filechooser");
  await page.getByRole("button", { name: "Add attachment" }).click();
  await (await chooser).setFiles({ name, mimeType, buffer });
};

try {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.evaluate(() => history.replaceState(null, "", "/relay/v1/phone/proof/"));
  const composer = page.getByRole("textbox", { name: "Message input" });
  const tiles = page.locator(".aui-attachment-tile");

  const camera = turned(await photo(4032, 3024, 60));
  await attach("IMG_0042.JPG", "image/jpeg", camera);
  await tiles.first().waitFor();
  const small = await photo(800, 600, 0);
  await attach("note.jpg", "image/jpeg", small);
  await tiles.nth(1).waitFor();
  await page.screenshot({ path: path.join(output, "phone-photos-added-390.png"), animations: "disabled" });

  await attach("party.gif", "image/gif", Buffer.concat([Buffer.from("GIF89a"), Buffer.alloc(7_000_000)]));
  await page.getByRole("alert").getByText("This picture is too large to send. Choose one under 6 MB.").waitFor();
  assert.equal(await tiles.count(), 2);
  await page.screenshot({ path: path.join(output, "phone-photos-too-large-390.png"), animations: "disabled" });
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);

  await composer.press("End");
  await composer.pressSequentially(" What is on these?");
  await page.getByRole("button", { name: "Send message" }).click();
  await page.waitForFunction(() => window.chatHarness.requests.some((r) => JSON.stringify(r).includes("data_url")), undefined, { timeout: 30_000 });
  const find = (value) => value && typeof value === "object" ? (Array.isArray(value.attachments) ? value.attachments : Object.values(value).map(find).find(Boolean)) : undefined;
  const requests = (await harnessRequests(page)).map((r) => ({ ...r, body: typeof r.body === "string" ? JSON.parse(r.body || "null") : r.body }));
  const sent = requests.map(find).find((list) => list?.[0]?.data_url);
  const seen = await page.evaluate((urls) => Promise.all(urls.map(async (url) => {
    const blob = await (await fetch(url)).blob(), image = await createImageBitmap(blob);
    const canvas = Object.assign(document.createElement("canvas"), { width: image.width, height: image.height }), drawing = canvas.getContext("2d");
    drawing.drawImage(image, 0, 0);
    return { width: image.width, height: image.height, bytes: blob.size, left: [...drawing.getImageData(20, image.height / 2, 1, 1).data.slice(0, 3)], right: [...drawing.getImageData(image.width - 20, image.height / 2, 1, 1).data.slice(0, 3)] };
  })), sent.map((item) => item.data_url));
  console.log(`camera photo: ${camera.length} bytes, 4032x3024 with a rotation flag -> ${seen[0].bytes} bytes, ${seen[0].width}x${seen[0].height}`);
  assert.deepEqual([seen[0].width, seen[0].height, sent[0].name, sent[0].content_type], [1536, 2048, "IMG_0042.jpg", "image/jpeg"]);
  assert.ok(seen[0].bytes < 2_000_000, "the photo got smaller");
  assert.ok(seen[0].right[2] > seen[0].left[2] + 60, `the sky moved from the top to the right side: ${JSON.stringify(seen[0])}`);
  assert.deepEqual([seen[1].width, seen[1].height, seen[1].bytes], [800, 600, small.length]);
  console.log("PASS: the photo is smaller and upright, the small picture is unchanged, the large GIF is refused and nothing else is lost.");
} finally {
  await harness.close();
}
