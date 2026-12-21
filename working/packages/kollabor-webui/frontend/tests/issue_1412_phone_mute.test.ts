import { expect, it, vi } from "vitest";
import { createPhoneAudio, MIC_SAMPLES, type PhoneCallTransport } from "../src/voice/phone-audio";

it("stops phone capture and sends no microphone frames while muted", async () => {
  const sent: string[] = [];
  const stoppedTracks: number[] = [];
  let micMessage: ((event: MessageEvent) => void) | null = null;
  let grants = 0;
  const transport: PhoneCallTransport = {
    callOpen: async (message) => ({
      ok: true,
      id: message.id,
      input_rate: 16_000,
      output_rate: 24_000,
      frame_ms: 200,
    }),
    callTick: async (message) => {
      sent.push(message.mic);
      return { ok: true, id: message.id, n: message.n, audio: "" };
    },
    callClose: async () => ({ ok: true }),
  };
  const stream = () => ({
    getTracks: () => [{ stop: () => stoppedTracks.push(grants) }],
  }) as unknown as MediaStream;
  const node = {
    port: {
      set onmessage(listener: ((event: MessageEvent) => void) | null) { micMessage = listener; },
      get onmessage() { return micMessage; },
      postMessage: () => undefined,
    },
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
    getUserMedia: async () => {
      grants += 1;
      return stream();
    },
  });

  await audio.start("voice-1", 1);
  const emitMic = () => {
    const pcm = new Float32Array(MIC_SAMPLES).fill(0.5);
    micMessage?.({ data: { type: "mic", pcm: pcm.buffer } } as MessageEvent);
  };
  emitMic();
  await vi.waitFor(() => expect(sent).toHaveLength(1));

  await audio.setMuted(true);
  expect(stoppedTracks).toEqual([1]);
  emitMic();
  await Promise.resolve();
  expect(sent).toHaveLength(1);

  await audio.setMuted(false);
  expect(grants).toBe(2);
  emitMic();
  await vi.waitFor(() => expect(sent).toHaveLength(2));
  await audio.stop();
});
