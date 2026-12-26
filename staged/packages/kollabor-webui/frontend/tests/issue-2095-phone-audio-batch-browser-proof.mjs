// Run from the frontend: node tests/issue-2095-phone-audio-batch-browser-proof.mjs <output-folder>
// CHROME_PATH may select a local Chromium executable. The required output folder receives the screenshot.
import assert from "node:assert/strict";
import { mkdir, readFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { chromium } from "playwright-core";
import { createServer } from "vite";

const here = path.dirname(fileURLToPath(import.meta.url));
const output = path.resolve(process.argv[2] ?? path.join(os.tmpdir(), "kollab-issue-2095-proof"));
const workletSource = await readFile(path.join(here, "../src/voice/phone-audio-worklet.js"), "utf8");
const vite = await createServer({
  root: path.resolve(here, ".."),
  configFile: path.resolve(here, "../vite.config.ts"),
  logLevel: "error",
  server: { middlewareMode: true },
  appType: "custom",
});

let browser;
try {
  const { createFrameAssembler, createResampler } = await vite.ssrLoadModule("/src/voice/phone-audio.ts");
  const directResampler = createResampler(48_000, 16_000);
  const directAssembler = createFrameAssembler();
  const expectedFrames = [];
  for (let block = 0; block < 75; block++) {
    const input = new Float32Array(128);
    for (let index = 0; index < input.length; index++) {
      input[index] = ((block * input.length + index) % 64 - 32) / 64;
    }
    expectedFrames.push(...directAssembler.push(directResampler.push(input)));
  }

  browser = await chromium.launch({
    headless: true,
    executablePath: process.env.CHROME_PATH ?? chromium.executablePath(),
  });
  const page = await browser.newPage({ viewport: { width: 900, height: 520 } });
  await page.setContent(`<!doctype html><html lang="en"><head><meta charset="utf-8"><style>
    body { margin: 0; padding: 48px; color: #172033; background: #f3f5f8; font: 16px/1.5 system-ui, sans-serif; }
    main { max-width: 680px; margin: 0 auto; padding: 32px; background: #fff; border-radius: 12px; }
    h1 { margin: 0; font-size: 24px; }
    p { margin: 8px 0 24px; color: #526072; }
    dl { display: grid; grid-template-columns: 1fr auto; gap: 14px 24px; margin: 0; }
    dt { color: #526072; } dd { margin: 0; font-weight: 650; text-align: right; }
    .result { margin-top: 24px; padding-top: 18px; border-top: 1px solid #dce2e9; font-weight: 650; }
  </style></head><body><main>
    <h1>PhoneLink microphone batch</h1>
    <p>Staged 48 kHz microphone input through the production AudioWorklet processor.</p>
    <dl>
      <dt>128-sample microphone quanta</dt><dd data-result="quanta"></dd>
      <dt>Microphone messages</dt><dd data-result="messages"></dd>
      <dt>Assembled PCM result</dt><dd data-result="pcm"></dd>
    </dl>
    <div class="result" data-result="continuity"></div>
  </main></body></html>`);

  const staged = await page.evaluate((source) => {
    const messages = [];
    class AudioWorkletProcessorHarness {
      constructor() {
        this.port = { onmessage: null, postMessage: (message) => messages.push(message) };
      }
    }
    let Processor;
    new Function("AudioWorkletProcessor", "sampleRate", "registerProcessor", source)(
      AudioWorkletProcessorHarness,
      48_000,
      (_name, processor) => { Processor = processor; },
    );
    const processor = new Processor();
    for (let block = 0; block < 75; block++) {
      const input = new Float32Array(128);
      for (let index = 0; index < input.length; index++) {
        input[index] = ((block * input.length + index) % 64 - 32) / 64;
      }
      processor.process([[input]], [[new Float32Array(128)]]);
    }
    const micMessages = messages.filter((message) => message.type === "mic");
    return {
      micMessageCount: micMessages.length,
      samples: micMessages.map((message) => Array.from(new Float32Array(message.pcm))),
    };
  }, workletSource);

  const batchedResampler = createResampler(48_000, 16_000);
  const batchedAssembler = createFrameAssembler();
  const actualFrames = staged.samples.flatMap((samples) =>
    batchedAssembler.push(batchedResampler.push(new Float32Array(samples))),
  );
  assert.equal(staged.micMessageCount, 5, "75 microphone quanta should become five 40 ms messages");
  assert.equal(actualFrames.length, 1, "the staged input should assemble one 200 ms PCM frame");
  assert.equal(actualFrames[0].byteLength, 6_400, "the PCM16 frame should contain 6,400 bytes");
  assert.deepEqual(actualFrames, expectedFrames, "batched PCM should match the continuous reference byte for byte");

  await page.evaluate(({ micMessageCount, frame }) => {
    document.querySelector('[data-result="quanta"]').textContent = "75";
    document.querySelector('[data-result="messages"]').textContent = String(micMessageCount);
    document.querySelector('[data-result="pcm"]').textContent = `${frame.samples.toLocaleString()} samples / ${frame.bytes.toLocaleString()} bytes`;
    document.querySelector('[data-result="continuity"]').textContent = "PCM matches the continuous 48 kHz reference byte for byte";
  }, { micMessageCount: staged.micMessageCount, frame: { samples: actualFrames[0].length / 2, bytes: actualFrames[0].byteLength } });
  await mkdir(output, { recursive: true });
  const screenshot = path.join(output, "issue-2095-phone-audio-batch.png");
  await page.screenshot({ path: screenshot, fullPage: true });
  process.stdout.write(`PhoneLink audio batch browser proof passed: 75 quanta, ${staged.micMessageCount} messages, byte-identical PCM; screenshot ${screenshot}\n`);
} finally {
  await browser?.close();
  await vite.close();
}
