import type { RoomLike } from "../../src/voice/room-controller";

type Pretend = { level: number; refuse: string };

/** The voice room of voice-microphone-3627.browser.mjs: no sound, and the test decides what the microphone does. */
export async function createLiveKitRoom(): Promise<RoomLike> {
  const pretend = (window as unknown as { __voice: Pretend }).__voice;
  return {
    connect: async () => undefined,
    setMicrophoneEnabled: async () => {
      if (pretend.refuse) throw new DOMException("Permission denied", pretend.refuse);
    },
    disconnect: () => undefined,
    onLocalSpeaking: () => undefined,
    onDisconnected: () => undefined,
    level: () => pretend.level,
  };
}
