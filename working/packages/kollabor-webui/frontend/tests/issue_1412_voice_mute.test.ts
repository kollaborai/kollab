import { expect, it } from "vitest";
import { VoiceRoomController } from "../src/voice/room-controller";

function voiceHarness(phone = false) {
  const calls: string[] = [];
  const room = {
    connect: async () => calls.push("connect"),
    setMicrophoneEnabled: async (enabled: boolean) => calls.push(`mic:${enabled}`),
    disconnect: () => calls.push("disconnect"),
    onLocalSpeaking: () => undefined,
    onDisconnected: () => undefined,
  };
  const api = {
    create: async () => ({
      voice_session_id: "voice-1",
      control_session_id: "session-1",
      conversation_session_id: "session-1",
      agent_id: "agent-1",
      thread_id: null,
      voice_provider_profile_id: "profile-1",
      voice_prompt_revision: "revision-1",
      state: "ready",
      generation: 1,
      detail: null,
      retryable: false,
    }),
    join: async () => ({ livekit_url: "wss://voice.test", participant_token: "token" }),
    stop: async () => calls.push("session-stop"),
    events: async () => new Promise<void>(() => undefined),
  };
  const phoneAudio = phone
    ? {
        prepare: () => undefined,
        start: async () => calls.push("phone-start"),
        stop: async () => calls.push("phone-stop"),
        setMuted: async (muted: boolean) => calls.push(`phone-muted:${muted}`),
        onError: () => undefined,
        droppedBytes: 0,
        queuedBytes: 0,
        droppedMicFrames: 0,
      }
    : undefined;
  const controller = new VoiceRoomController(api as never, async () => room, phoneAudio as never);
  return { calls, controller };
}

it("toggles the desktop microphone without ending the active voice session", async () => {
  const { calls, controller } = voiceHarness();
  await controller.start("session-1", null);
  const toggleMicrophone = Reflect.get(controller, "toggleMicrophone") as () => Promise<void>;

  await toggleMicrophone.call(controller);
  expect(calls).toEqual(["connect", "mic:true", "mic:false"]);
  expect(controller.getState()).toMatchObject({ state: "connecting", micAvailable: true, micMuted: true });

  await toggleMicrophone.call(controller);
  expect(calls).toEqual(["connect", "mic:true", "mic:false", "mic:true"]);
  expect(controller.getState()).toMatchObject({ state: "connecting", micAvailable: true, micMuted: false });
  expect(calls).not.toContain("session-stop");
});

it("toggles PhoneLink capture without closing its active call", async () => {
  const { calls, controller } = voiceHarness(true);
  await controller.start("session-1", null);
  const toggleMicrophone = Reflect.get(controller, "toggleMicrophone") as () => Promise<void>;

  await toggleMicrophone.call(controller);
  await toggleMicrophone.call(controller);
  expect(calls).toEqual(["phone-start", "phone-muted:true", "phone-muted:false"]);
  expect(controller.getState()).toMatchObject({ state: "connecting", micAvailable: true, micMuted: false, view: { voice_session_id: "voice-1" } });
  expect(calls).not.toContain("phone-stop");
  expect(calls).not.toContain("session-stop");
});
