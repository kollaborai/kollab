import { onMicrophonePick, pickedMicrophone } from "./device-microphone";
import { loudness } from "./microphone";
import type { RoomLike } from "./room-controller";

/**
 * The real LiveKit room, loaded on demand so the SDK stays out of the main
 * bundle until someone clicks the voice button. Remote audio (the assistant's
 * voice) is attached to hidden audio elements.
 */
export async function createLiveKitRoom(): Promise<RoomLike> {
  const { Room, RoomEvent, Track, createAudioAnalyser } = await import("livekit-client");
  const picked = pickedMicrophone();
  const room = new Room({
    adaptiveStream: false,
    dynacast: false,
    ...(picked && { audioCaptureDefaults: { deviceId: { ideal: picked.id } } }),
  });
  const audio = new Set<HTMLMediaElement>();
  const sound = new Float32Array(1024);
  let ear: ReturnType<typeof createAudioAnalyser> | null = null;
  const hear = () => {
    const track = room.localParticipant.getTrackPublication(Track.Source.Microphone)?.audioTrack;
    if (ear || !track) return;
    try {
      ear = createAudioAnalyser(track, { fftSize: sound.length });
    } catch {
      // Only the glow needs it; voice works without.
    }
  };
  const deaf = () => {
    void ear?.cleanup();
    ear = null;
  };
  /** Another pick while the talk goes on. A microphone that will not open leaves the one that is open. */
  const leavePick = onMicrophonePick(() => {
    void room.switchActiveDevice("audioinput", pickedMicrophone()?.id ?? "default", false).then(() => {
      deaf();
      hear();
    }, () => undefined);
  });
  room.on(RoomEvent.TrackSubscribed, (track) => {
    if (track.kind !== Track.Kind.Audio) return;
    const el = track.attach();
    audio.add(el);
    document.body.appendChild(el);
  });
  room.on(RoomEvent.TrackUnsubscribed, (track) => {
    track.detach().forEach((el) => {
      audio.delete(el);
      el.remove();
    });
  });
  return {
    connect: (url, token) => room.connect(url, token),
    async setMicrophoneEnabled(on) {
      await room.localParticipant.setMicrophoneEnabled(on);
      if (on) hear();
    },
    level() {
      if (!ear) return 0;
      ear.analyser.getFloatTimeDomainData(sound);
      return loudness(sound);
    },
    disconnect() {
      leavePick();
      deaf();
      audio.forEach((el) => el.remove());
      audio.clear();
      return room.disconnect();
    },
    onLocalSpeaking: (cb) =>
      room.on(RoomEvent.ActiveSpeakersChanged, (speakers) => cb(speakers.some((p) => p === room.localParticipant))),
    onDisconnected: (cb) => room.on(RoomEvent.Disconnected, cb),
  };
}
