import { expect, it, vi } from "vitest";
import { createPhoneAudio, MIC_SAMPLES, type PhoneCallTransport } from "../src/voice/phone-audio";

it("reuses sequence credit for frames muted before their transport call starts", async () => {
  const sent: number[] = [];
  let micMessage: ((event: MessageEvent) => void) | null = null;
  const transport: PhoneCallTransport = {
    callOpen: async (message) => ({ ok: true, id: message.id, input_rate: 16_000, output_rate: 24_000, frame_ms: 200 }),
    callTick: async (message) => {
      sent.push(message.n);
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
  emitMic();
  emitMic();
  await audio.setMuted(true);
  await Promise.resolve();
  await audio.setMuted(false);
  emitMic();

  await vi.waitFor(() => expect(sent).toEqual([0]));
  await audio.stop();
});
