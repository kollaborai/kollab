import { spawn } from "node:child_process";
import { dirname, resolve } from "node:path";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";
import { describe, expect, it, vi } from "vitest";
import { createPhoneAudio, type PhoneCallTransport } from "../src/voice/phone-audio";

const VS_ID = "0ec4d9a2-0000-4000-8000-000000000001";
const ENGINE_AUDIO_MODULE = resolve(
  dirname(fileURLToPath(import.meta.url)),
  "../../../kollabor-engine/src/kollabor_engine/phone_audio.py",
);
const managerProgram = String.raw`
import asyncio, base64, json, sys
import importlib.util, os
spec = importlib.util.spec_from_file_location("phone_audio", os.environ["KOLLAB_PHONE_AUDIO_MODULE"])
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)
PhoneAudioManager, PhoneCallError = module.PhoneAudioManager, module.PhoneCallError

class Bridge:
    async def send_mic(self, n, pcm):
        self.output = bytes([30, 0]) * 4800 if n % 10 == 0 else b""
    def take_output(self):
        output = self.output
        self.output = b""
        return output
    async def close(self):
        pass

async def open_bridge(*_):
    bridge = Bridge()
    bridge.output = b""
    return bridge

async def main():
    manager = PhoneAudioManager(open_bridge)
    session = object()
    while True:
        line = await asyncio.to_thread(sys.stdin.readline)
        if not line:
            break
        request = json.loads(line)
        op = request["op"]
        try:
            if op == "call_open":
                result = await manager.open("phone", session, request["id"], request["voice_session_id"], request["generation"])
            elif op == "call_tick":
                result = await manager.tick("phone", session, request["id"], request["n"], base64.b64decode(request["mic"]))
            else:
                await manager.close("phone", session, request["id"])
                result = {"ok": True}
        except PhoneCallError as error:
            result = {"ok": False, "error": error.code}
        result.update({"op": op, "id": request["id"]})
        if op == "call_tick":
            result["n"] = request["n"]
        print(json.dumps(result), flush=True)
        if op == "call_close":
            break
    await manager.shutdown()

asyncio.run(main())
`;

function phoneAudioManagerTransport(sent: { n: number; mic: string }[]) {
  const child = spawn(process.env.PYTHON ?? "python", ["-u", "-c", managerProgram], {
    env: {
      ...process.env,
      KOLLAB_PHONE_AUDIO_MODULE: ENGINE_AUDIO_MODULE,
    },
    stdio: ["pipe", "pipe", "pipe"],
  });
  const lines = createInterface({ input: child.stdout });
  const pending = new Map<string, (response: Record<string, unknown>) => void>();
  const errors = new Map<string, (error: Error) => void>();
  const key = (message: { op: string; id: string; n?: number }) =>
    `${message.op}:${message.id}:${message.n ?? ""}`;
  let stderr = "";
  child.stderr.setEncoding("utf8").on("data", (chunk: string) => { stderr += chunk; });
  lines.on("line", (line) => {
    const response = JSON.parse(line) as Record<string, unknown> & { op: string; id: string; n?: number };
    const responseKey = key(response);
    pending.get(responseKey)?.(response);
    pending.delete(responseKey);
    errors.delete(responseKey);
  });
  child.on("close", (code) => {
    for (const [responseKey, reject] of errors) {
      reject(new Error(`PhoneAudioManager exited (${code}): ${stderr}`));
      errors.delete(responseKey);
    }
  });
  const request = <T extends { op: string; id: string; n?: number }>(message: T) =>
    new Promise<Record<string, unknown>>((resolveResponse, reject) => {
      const responseKey = key(message);
      pending.set(responseKey, resolveResponse);
      errors.set(responseKey, reject);
      child.stdin.write(`${JSON.stringify(message)}\n`, (error) => {
        if (error) reject(error);
      });
    });
  const transport: PhoneCallTransport = {
    callOpen: (message) => request(message),
    callTick: (message) => {
      sent.push({ n: message.n, mic: message.mic });
      return request(message);
    },
    callClose: (message) => request(message),
  };
  const exited = new Promise<void>((resolveExit) => child.once("close", () => resolveExit()));
  return { transport, exited };
}

describe("PhoneLink mute keeps the engine call alive", () => {
  it("plays assistant audio through five muted seconds and resumes contiguous live mic frames", async () => {
    const sent: { n: number; mic: string }[] = [];
    const playback: Record<string, unknown>[] = [];
    const errors: string[] = [];
    const tracks: { stopped: boolean; stop(): void }[] = [];
    let listener: ((event: MessageEvent) => void) | null = null;
    const { transport, exited } = phoneAudioManagerTransport(sent);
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
    audio.onError((error) => errors.push(error.message));

    try {
      await audio.start(VS_ID, 1);
      listener?.({
        data: { type: "mic", pcm: new Float32Array(3201).fill(0.25).buffer },
      } as MessageEvent);
      await vi.waitFor(() => expect(sent).toHaveLength(1));
      await vi.waitFor(() => expect(playback.some(({ type }) => type === "play")).toBe(true));
      await audio.setMuted(true);
      expect(tracks).toHaveLength(1);

      await vi.waitFor(() => {
        // The first frame went out before the mute, then one silent frame each 200 ms: more than five muted seconds.
        expect(sent.slice(1).length).toBeGreaterThanOrEqual(26);
        expect(playback.filter(({ type }) => type === "play").length).toBeGreaterThan(1);
        expect(tracks[0].stopped).toBe(true);
      });
      expect(sent.slice(1).every(({ mic }) => atob(mic).split("").every((c) => c === "\0"))).toBe(true);

      await audio.setMuted(false);
      const muted = sent.length;
      expect(tracks[1].stopped).toBe(false);
      listener?.({
        data: { type: "mic", pcm: new Float32Array(6401).fill(0.75).buffer },
      } as MessageEvent);
      await vi.waitFor(() => expect(sent.length > muted || errors.length > 0).toBe(true));
      expect(errors).toEqual([]);
      expect(sent.map(({ n }) => n)).toEqual(Array.from({ length: sent.length }, (_, n) => n));
      expect(sent.slice(1).some(({ mic }) => atob(mic).charCodeAt(0) !== 0)).toBe(true);
    } finally {
      await audio.stop();
      await exited;
    }
  });
});
