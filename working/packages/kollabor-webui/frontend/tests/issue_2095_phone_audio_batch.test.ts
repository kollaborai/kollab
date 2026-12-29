import { expect, it } from "vitest";
import { runInNewContext } from "node:vm";
import workletSource from "../src/voice/phone-audio-worklet.js?raw";
import { createFrameAssembler, createResampler } from "../src/voice/phone-audio";

function worklet(rate: number) {
  const messages: { type: string; pcm?: ArrayBuffer }[] = [];
  class Base {
    port = { onmessage: null as null | ((event: { data: { type: string } }) => void),
      postMessage: (message: { type: string; pcm?: ArrayBuffer }) => messages.push(message) };
  }
  let Processor!: new () => Base & { process(inputs: Float32Array[][], outputs: Float32Array[][]): boolean };
  runInNewContext(workletSource, { AudioWorkletProcessor: Base, sampleRate: rate, Float32Array,
    registerProcessor: (_name: string, cls: typeof Processor) => { Processor = cls; } });
  return { processor: new Processor(), messages };
}

it("batches microphone quanta without changing the resulting PCM frames", () => {
  const { processor, messages } = worklet(48_000);
  const directResampler = createResampler(48_000, 16_000);
  const directAssembler = createFrameAssembler();
  const expected: Uint8Array[] = [];
  for (let block = 0; block < 150; block++) {
    const input = Float32Array.from({ length: 128 }, (_, i) => Math.sin((block * 128 + i) / 17));
    expected.push(...directAssembler.push(directResampler.push(input)));
    processor.process([[input]], [[new Float32Array(128)]]);
    if (block === 74) expect(messages.length).toBeLessThanOrEqual(10);
  }
  const batchedResampler = createResampler(48_000, 16_000);
  const batchedAssembler = createFrameAssembler();
  const actual = messages.flatMap((message) => message.pcm
    ? batchedAssembler.push(batchedResampler.push(new Float32Array(message.pcm))) : []);
  expect(actual.length).toBeGreaterThan(0);
  expect(actual).toEqual(expected);
});

it("limits idle playback state reports and discards a partial mic batch on reset", () => {
  const { processor, messages } = worklet(48_000);
  processor.process([[new Float32Array(128).fill(1)]], [[new Float32Array(128)]]);
  processor.port.onmessage!({ data: { type: "reset_mic" } });
  for (let i = 0; i < 375; i++) processor.process([], [[new Float32Array(128)]]);
  const states = messages.filter((message) => message.type === "play_state");
  expect(states.length).toBeGreaterThanOrEqual(5);
  expect(states.length).toBeLessThanOrEqual(25);
  messages.length = 0;
  for (let i = 0; i < 75; i++) processor.process([[new Float32Array(128).fill(-1)]], [[new Float32Array(128)]]);
  const pcm = messages.find((message) => message.pcm)?.pcm;
  expect(pcm).toBeDefined();
  expect(Array.from(new Float32Array(pcm!)).every((sample) => sample === -1)).toBe(true);
});
