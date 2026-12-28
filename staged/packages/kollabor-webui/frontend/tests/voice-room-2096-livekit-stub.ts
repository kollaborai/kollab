import type { RoomLike } from "../src/voice/room-controller";

declare global {
  interface Window {
    __voiceRoom2096Proof: {
      roomConnected: boolean;
      microphoneEnabled: boolean;
    };
  }
}

export async function createLiveKitRoom(): Promise<RoomLike> {
  return {
    connect: async () => {
      window.__voiceRoom2096Proof.roomConnected = true;
    },
    setMicrophoneEnabled: async (enabled) => {
      window.__voiceRoom2096Proof.microphoneEnabled = enabled;
    },
    disconnect: () => {
      window.__voiceRoom2096Proof.roomConnected = false;
    },
    onLocalSpeaking: () => undefined,
    onDisconnected: () => undefined,
  };
}
