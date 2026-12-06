import { describe, expect, it, vi } from "vitest";
import { createPhoneAudio, MIC_BYTES, type PhoneCallTransport } from "../src/voice/phone-audio";

const VS_ID = "0ec4d9a2-0000-4000-8000-000000000001";

describe("PhoneLink mute keeps the engine call alive", () => {
  it("plays assistant audio through five muted seconds and resumes contiguous live mic frames", async () => {
    vi.useFakeTimers();
    const sent: { n: number; mic: string }[] = [];
    const playback: Record<string, unknown>[] = [];
    const tracks: { stopped: boolean; stop(): void }[] = [];
    let listener: ((event: MessageEvent) => void) | null = null;
    let lastTick = Date.now();
    const transport: PhoneCallTransport = {
      async callOpen(message) {
        return { ok: true, id: message.id, input_rate: 16000, output_rate: 24000, frame_ms: 200 };
      },
      async callTick(message) {
        if (Date.now() - lastTick > 3000) throw new Error("timeout");
        lastTick = Date.now();
        sent.push({ n: message.n, mic: message.mic });
        return {
          ok: true,
          id: message.id,
          n: message.n,
          audio: btoa(String.fromCharCode(...new Uint8Array(MIC_BYTES))),
        };
      },
      async callClose() { return { ok: true }; },
    };
    const node = {
      port: {
        set onmessage(value: typeof listener) { listener = value; },
        get onmessage() { return listener; },
        postMessage(message: Record<string, unknown>) {
          playback.push(message);
          queueMicrotask(() => {
            if (message.type === "play_reserve") {
              listener?.({ data: { type: "reserve_ack", id: message.id } } as MessageEvent);
            } else if (message.type === "play") {
              listener?.({ data: { type: "play_ack", id: message.id } } as MessageEvent);
            }
          });
        },
      },
      connect() {},
      disconnect() {},
    } as unknown as AudioWorkletNode;
    const stream = { getTracks: () => tracks } as unknown as MediaStream;
    const audio = createPhoneAudio({
      transport,
      workletUrl: "stub://phone-audio",
      audioContextFactory: () => ({
        sampleRate: 16000,
        state: "running",
        resume: async () => undefined,
        close: async () => undefined,
        destination: {},
        audioWorklet: { addModule: async () => undefined },
        createMediaStreamSource: () => ({ connect() {}, disconnect() {} }),
      }) as unknown as AudioContext,
      workletNodeFactory: () => node,
      getUserMedia: async () => {
        tracks.push({ stopped: false, stop() { this.stopped = true; } });
        return stream;
      },
    });

    try {
      await audio.start(VS_ID, 1);
      listener?.({
        data: { type: "mic", pcm: new Float32Array(3201).fill(0.25).buffer },
      } as MessageEvent);
      await vi.waitFor(() => expect(sent).toHaveLength(1));
      await vi.waitFor(() => expect(playback.some(({ type }) => type === "play")).toBe(true));
      await audio.setMuted(true);
      expect(tracks).toHaveLength(1);

      await vi.advanceTimersByTimeAsync(5200);
      expect(sent).toHaveLength(27);
      expect(sent.slice(1).every(({ mic }) => atob(mic).split("").every((c) => c === "\0"))).toBe(true);
      expect(playback.filter(({ type }) => type === "play").length).toBeGreaterThan(1);
      expect(tracks[0].stopped).toBe(true);

      await audio.setMuted(false);
      expect(tracks[1].stopped).toBe(false);
      listener?.({
        data: { type: "mic", pcm: new Float32Array(3201).fill(0.75).buffer },
      } as MessageEvent);
      await vi.waitFor(() => expect(sent).toHaveLength(28));
      expect(sent.map(({ n }) => n)).toEqual(Array.from({ length: sent.length }, (_, n) => n));
      expect(sent.slice(1).some(({ mic }) => atob(mic).charCodeAt(0) !== 0)).toBe(true);
    } finally {
      await audio.stop();
      vi.useRealTimers();
    }
  });
});
