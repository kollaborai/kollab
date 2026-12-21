// PhoneLink voice calls use the authenticated relay channel (src/voice/phone-audio.ts),
// never LiveKit WebRTC. Aliasing livekit-client to this stub in the phone-app Vite build
// keeps ~500 KB of unreachable WebRTC code out of the phone bundle (#2057).

export const RoomEvent = {
  TrackSubscribed: "trackSubscribed",
  TrackUnsubscribed: "trackUnsubscribed",
  ActiveSpeakersChanged: "activeSpeakersChanged",
  Disconnected: "disconnected",
} as const;

export const Track = {
  Kind: {
    Audio: "audio",
    Video: "video",
  },
} as const;

export class Room {
  readonly localParticipant = {
    async setMicrophoneEnabled(): Promise<void> {
      throw new Error("LiveKit voice is unavailable in PhoneLink.");
    },
  };

  on(): this {
    return this;
  }

  async connect(): Promise<void> {
    throw new Error("LiveKit voice is unavailable in PhoneLink.");
  }

  async disconnect(): Promise<void> {}
}
