import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import test from "node:test";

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
const { VoiceRoomController } = await import("../src/voice/room-controller.ts");

const view = {
  voice_session_id: "v1",
  control_session_id: "s1",
  conversation_session_id: "s1",
  agent_id: "a",
  thread_id: null,
  voice_provider_profile_id: "p",
  voice_prompt_revision: "r",
  state: "ready",
  generation: 1,
  detail: null,
  retryable: false,
} as never;

test("six healthy SSE drops do not exhaust the voice room retry budget", async () => {
  let follows = 0;
  let seq = 0;
  let abortSignal: AbortSignal | undefined;
  const api = {
    create: async () => view,
    join: async () => ({ livekit_url: "ws://x", participant_token: "t" }),
    stop: async () => view,
    events: async (_id: string, _cursor: string | null, signal: AbortSignal, onEvent: (e: never) => void) => {
      follows++;
      abortSignal = signal;
      onEvent({
        schema_version: 1,
        event_id: String(++seq),
        event: "voice.state",
        voice_session_id: "v1",
        turn_id: null,
        generation: 1,
        sequence: seq,
        occurred_at_utc_ms: 0,
        payload: { state: "listening" },
      } as never);
      if (follows < 7) return;
      await new Promise<void>((resolve) => signal.addEventListener("abort", () => resolve(), { once: true }));
    },
  };
  const room = {
    connect: async () => undefined,
    setMicrophoneEnabled: async () => undefined,
    disconnect: () => undefined,
    onLocalSpeaking: () => undefined,
    onDisconnected: () => undefined,
  };
  const controller = new VoiceRoomController(api as never, async () => room);
  await controller.start("s1", null);
  const deadline = Date.now() + 12000;
  while (follows < 7 && Date.now() < deadline) await new Promise((resolve) => setTimeout(resolve, 20));
  assert.equal(follows, 7, "healthy events should reset the retry counter after each drop");
  assert.equal(controller.getState().state, "listening");
  await controller.stop();
  assert.equal(abortSignal?.aborted, true);
});
