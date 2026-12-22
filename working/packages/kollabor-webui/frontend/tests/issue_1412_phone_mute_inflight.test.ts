import { expect, it, vi } from "vitest";
import { createPhoneAudio, MIC_SAMPLES, type PhoneCallTransport } from "../src/voice/phone-audio";

it("retries a failed in-flight sequence after microphone unmute", async () => {
  const sent: number[] = [];
  let rejectFirst!: (error: Error) => void;
  let micMessage: ((event: MessageEvent) => void) | null = null;
  const transport: PhoneCallTransport = {
    callOpen: async (message) => ({ ok: true, id: message.id, input_rate: 16_000, output_rate: 24_000, frame_ms: 200 }),
    callTick: async (message) => {
      sent.push(message.n);
      if (sent.length === 1) return await new Promise((_, reject) => { rejectFirst = reject; });
      return { ok: true, id: message.id, n: message.n, audio: "" };
    },
    callClose: async () => ({ ok: true }),
  };
  const stream = () => ({ getTracks: () => [{ stop: () => undefined }] }) as unknown as MediaStream;
  const node = {
    port: { set onmessage(listener: ((event: MessageEvent) => void) | null) { micMessage = listener; }, postMessage: () => undefined },
    connect: () => undefined,
    disconnect: () => undefined,
  } as unknown as AudioWorkletNode;
  const context = {
    sampleRate: 16_000,
    state: "running",
    destination: {},
    resume: async () => undefined,
    close: async () => undefined,
    audioWorklet: { addModule: async () => undefined },
    createMediaStreamSource: () => ({ connect: () => undefined, disconnect: () => undefined }),
  } as unknown as AudioContext;
  const audio = createPhoneAudio({
    transport,
    workletUrl: "stub://phone-audio-worklet",
    audioContextFactory: () => context,
    workletNodeFactory: () => node,
    getUserMedia: async () => stream(),
  });
  const emitMic = () => micMessage?.({ data: { type: "mic", pcm: new Float32Array(MIC_SAMPLES).fill(0.5).buffer } } as MessageEvent);

  await audio.start("voice-1", 1);
  emitMic();
  await vi.waitFor(() => expect(sent).toEqual([0]));
  await audio.setMuted(true);
  rejectFirst(new Error("temporary transport failure"));
  await Promise.resolve();
  await audio.setMuted(false);
  emitMic();

  await vi.waitFor(() => expect(sent).toEqual([0, 0, 1]));
  await audio.stop();
});
