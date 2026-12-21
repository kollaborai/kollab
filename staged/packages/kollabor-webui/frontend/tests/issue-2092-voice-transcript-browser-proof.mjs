// Stage real voice transcript events through the room reducer and capture their visible transcript lines.
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { registerHooks } from "node:module";
import { fileURLToPath } from "node:url";

import { chromium } from "playwright-core";

registerHooks({
  resolve: (specifier, context, next) => {
    try {
      return next(specifier, context);
    } catch (error) {
      if (!specifier.startsWith(".")) throw error;
      return next(`${specifier}.ts`, context);
    }
  },
});

const { initialRoomState, reduceVoiceEvent } = await import("../src/voice/room-state.ts");
const here = path.dirname(fileURLToPath(import.meta.url));
const output = path.resolve(process.argv[2] ?? path.join(os.tmpdir(), "kollab-issue-2092-proof"));
const browser = await chromium.launch({
  headless: true,
  executablePath: process.env.CHROME_PATH ?? chromium.executablePath(),
});

try {
  await mkdir(output, { recursive: true });
  const page = await browser.newPage({ viewport: { width: 720, height: 300 } });
  await page.setContent(`<!doctype html><html lang="en"><head><meta charset="utf-8"><style>
    body { margin: 0; padding: 32px; color: #171717; background: #fff; font: 16px/1.5 system-ui, sans-serif; }
    main { max-width: 620px; margin: auto; }
    h1 { margin: 0 0 20px; font-size: 18px; font-weight: 600; }
    ol { margin: 0; padding: 0; list-style: none; }
    li { padding: 12px 0; border-top: 1px solid #ddd; }
    small { display: block; color: #666; font-size: 12px; }
  </style></head><body><main><h1>Voice transcript</h1><ol aria-live="polite" data-testid="transcripts"></ol></main></body></html>`);

  let state = initialRoomState;
  let sequence = 0;
  const publish = async (transcriptId, revision, final, text) => {
    state = reduceVoiceEvent(state, {
      schema_version: 1,
      event_id: `event-${++sequence}`,
      event: "voice.transcript",
      voice_session_id: "proof-session",
      turn_id: "tool-turn",
      generation: 1,
      sequence,
      occurred_at_utc_ms: sequence,
      payload: {
        transcript_id: transcriptId,
        turn_id: "tool-turn",
        speaker: "assistant",
        revision,
        final,
        chunk_index: 0,
        chunk_count: 1,
        display_text_chunk: text,
      },
    });
    await page.evaluate((lines) => {
      const root = document.querySelector("[data-testid=transcripts]");
      if (!root) throw new Error("transcript list missing");
      root.replaceChildren(...lines.map((line) => {
        const item = document.createElement("li");
        const speaker = document.createElement("small");
        speaker.textContent = line.speaker === "assistant" ? "Assistant" : "You";
        item.append(speaker, document.createTextNode(line.text));
        item.dataset.final = String(line.final);
        return item;
      }));
    }, state.lines);
  };

  await publish("reply-one", 1, false, "Partial reply");
  await publish("reply-one", 2, false, "Partial reply grows");
  await publish("reply-one", 3, false, "Partial reply grows again");
  await publish("reply-one", 4, true, "The final answer is complete.");
  await publish("reply-two", 1, true, "The answer after the tool call is visible too.");

  const lines = await page.locator("[data-testid=transcripts] li").allTextContents();
  assert.deepEqual(lines.map((line) => line.replace("Assistant", "").trim()), [
    "The final answer is complete.",
    "The answer after the tool call is visible too.",
  ]);
  await page.screenshot({ path: path.join(output, "issue-2092-final-transcripts.png"), fullPage: true });
  process.stdout.write("Voice transcript browser proof passed: issue-2092-final-transcripts.png\n");
} finally {
  await browser.close();
}
