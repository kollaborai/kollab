import { missingMicrophone } from "./device-microphone";
import { initialRoomState, isActive, reduceVoiceEvent, type VoiceRoomState } from "./room-state";
import type { VoiceApi } from "./voice-api";
import { encodeCursor } from "./voice-api";
import type { VoiceSessionView, VoiceStopReason } from "./types";
import type { PhoneAudio } from "./phone-audio";

/** The slice of livekit-client's Room the controller uses (mocked in tests). */
export type RoomLike = {
  connect(url: string, token: string): Promise<unknown>;
  /** Asks the browser for the mic; only ever called from a user click. */
  setMicrophoneEnabled(on: boolean): Promise<unknown>;
  disconnect(): unknown;
  /** Fires with whether the local user is an active speaker. */
  onLocalSpeaking(cb: (speaking: boolean) => void): void;
  onDisconnected(cb: () => void): void;
  /** How loud the local microphone is right now, 0 to 1. */
  level?(): number;
};

const MAX_STREAM_RETRIES = 3;
/** States that mean the runtime is up; the worker can report one before "ready" is seen. */
const LIVE = new Set(["ready", "listening", "hearing", "thinking", "speaking"]);

const errorText = (reason: unknown) =>
  (reason instanceof Error ? reason.message : String(reason)).replace(/^\d{3}: /, "");

/** The browser names why it gives no microphone; its message is for programmers and differs per browser. */
export const troubleWith = (reason: unknown): VoiceRoomState["trouble"] => {
  const name = reason instanceof Error || reason instanceof DOMException ? reason.name : "";
  if (name === "NotAllowedError" || name === "SecurityError") return "blocked";
  return name === "NotFoundError" || name === "OverconstrainedError" ? "missing" : null;
};

/**
 * One voice room: create -> event stream -> join -> mic. State lives in
 * VoiceRoomState; the engine's SSE is the source of truth for everything but
 * the local mic and speaking flags.
 */
export class VoiceRoomController {
  private state: VoiceRoomState = initialRoomState;
  private listeners = new Set<() => void>();
  private abort: AbortController | null = null;
  private room: RoomLike | null = null;
  private view: VoiceSessionView | null = null;
  /** Bumps on every start/stop so a late callback from an old room is ignored. */
  private epoch = 0;
  /** The create in flight: a stop before it answers ends the session it makes. */
  private creating: Promise<VoiceSessionView> | null = null;
  /** The last talk, while it still closes. A start waits for it, or the engine hands out that same talk. */
  private closing: Promise<void> | null = null;
  private phoneConnected = false;

  private api: VoiceApi;
  private createRoom: () => Promise<RoomLike>;
  private phoneAudio: PhoneAudio | undefined;

  constructor(api: VoiceApi, createRoom: () => Promise<RoomLike>, phoneAudio?: PhoneAudio) {
    this.api = api;
    this.createRoom = createRoom;
    this.phoneAudio = phoneAudio;
    phoneAudio?.onError((error) => {
      if (!this.view || !this.phoneConnected) return;
      this.set({ state: "error", error: errorText(error), retryable: true });
      void this.teardown("error");
    });
  }

  getState = () => this.state;

  subscribe = (cb: () => void) => {
    this.listeners.add(cb);
    return () => {
      this.listeners.delete(cb);
    };
  };

  private set(patch: Partial<VoiceRoomState>) {
    this.state = { ...this.state, ...patch };
    this.listeners.forEach((cb) => cb());
  }

  /** How loud the person is right now, 0 to 1. */
  level = () => (this.state.micMuted ? 0 : (this.phoneAudio?.level ?? this.room?.level?.() ?? 0));

  /** Drop what went wrong: the person goes on typing. */
  forget() {
    const { state, error, trouble, micError, instead } = this.state;
    if (!error && !trouble && !micError && !instead) return;
    this.set({ state: isActive(this.state) ? state : "idle", error: null, trouble: null, micError: null, instead: null });
  }

  /** The microphone is open. When it is not the picked one, say so. */
  private hears(epoch: number) {
    this.set({ micAvailable: true });
    void missingMicrophone().then((instead) => epoch === this.epoch && this.set({ instead }), () => undefined);
  }

  /** Voice cannot start here at all. */
  refuse(why: string) {
    this.set({ ...initialRoomState, state: "error", error: why });
  }

  /** The browser will not ask for the microphone again: only its own setting helps. */
  denied() {
    this.set({ trouble: "denied" });
  }

  async start(sessionId: string, threadId: string | null) {
    if (this.view || this.state.state === "starting") return;
    const epoch = ++this.epoch;
    this.set({ ...initialRoomState, state: "starting" });
    try {
      // Capture and audio playback must be unlocked synchronously by the tap.
      this.phoneAudio?.prepare();
      if (this.closing) await this.closing;
      if (epoch !== this.epoch) return;
      const creating = this.api.create(sessionId, threadId);
      this.creating = creating;
      const view = await creating.finally(() => (this.creating = null));
      if (epoch !== this.epoch) return; // stop() ends the session it made
      this.view = view;
      this.set({ view, state: view.state, detail: view.detail });
      this.follow(view, epoch);
      // The engine refuses a join until its runtime is ready (models may still be
      // loading or downloading); the event stream says when it is.
      await this.untilReady(epoch);
      if (epoch !== this.epoch) return;
      if (this.phoneAudio) {
        this.set({ state: "connecting" });
        await this.phoneAudio.start(view.voice_session_id, view.generation);
        if (epoch === this.epoch) {
          this.phoneConnected = true;
          this.hears(epoch);
        }
        return;
      }
      const ticket = await this.api.join(view.voice_session_id, view.generation);
      if (epoch !== this.epoch) return;
      this.set({ state: "requesting_permission" });
      const room = await this.createRoom();
      if (epoch !== this.epoch) return; // stopped while it was built: never connect it
      this.room = room;
      room.onLocalSpeaking((userSpeaking) => epoch === this.epoch && this.set({ userSpeaking }));
      room.onDisconnected(() => epoch === this.epoch && void this.stop("disconnect"));
      this.set({ state: "connecting" });
      await room.connect(ticket.livekit_url, ticket.participant_token);
      if (epoch !== this.epoch) return room.disconnect();
      await room.setMicrophoneEnabled(true);
      if (epoch === this.epoch) this.hears(epoch);
    } catch (reason) {
      if (epoch !== this.epoch) return;
      this.set({ state: "error", error: errorText(reason), trouble: troubleWith(reason), retryable: true });
      await this.teardown("error");
    }
  }

  /** Resolve once the runtime is ready (or the start was superseded); reject if it fails first. */
  private untilReady(epoch: number) {
    return new Promise<void>((resolve, reject) => {
      const check = () => {
        const { state, error, detail } = this.state;
        if (epoch !== this.epoch || LIVE.has(state)) {
          unsubscribe();
          resolve();
        } else if (state === "error" || state === "stopped" || state === "disconnected") {
          unsubscribe();
          reject(new Error(error || detail || "Voice could not start."));
        }
      };
      const unsubscribe = this.subscribe(check);
      check();
    });
  }

  async stop(reason: VoiceStopReason = "user") {
    if (!this.view && this.state.state !== "starting") return;
    this.set({ state: "stopping" });
    await this.teardown(reason);
    if (this.state.state === "stopping") this.set({ state: "stopped" });
  }

  /** Mute the local input without ending the current voice session. */
  async toggleMicrophone() {
    if (!this.view || !this.state.micAvailable || this.state.micPending || this.state.state === "stopping") return;
    const nextMuted = !this.state.micMuted;
    const epoch = this.epoch;
    this.set({ micPending: true, micError: null, trouble: null });
    try {
      if (this.phoneAudio) {
        await this.phoneAudio.setMuted(nextMuted);
      } else if (this.room) {
        await this.room.setMicrophoneEnabled(!nextMuted);
      } else {
        throw new Error("The microphone is not connected yet.");
      }
      if (epoch === this.epoch) this.set({ micMuted: nextMuted });
    } catch (reason) {
      if (epoch === this.epoch) this.set({ micError: errorText(reason), trouble: troubleWith(reason) });
    } finally {
      if (epoch === this.epoch) this.set({ micPending: false });
    }
  }

  /** Let go of the microphone and the room at once, then end the talk on the engine. */
  private teardown(reason: VoiceStopReason): Promise<void> {
    const { view, creating, room, closing } = this;
    this.view = null;
    this.creating = null;
    this.room = null;
    this.epoch++;
    this.abort?.abort();
    this.abort = null;
    this.phoneConnected = false;
    this.closing = (async () => {
      if (this.phoneAudio) await this.phoneAudio.stop();
      await room?.setMicrophoneEnabled(false).catch(() => undefined); // the room may already be gone
      room?.disconnect();
      // Still creating: end that session once create answers.
      const made = view ?? (await creating?.catch(() => null));
      if (made) await this.api.stop(made.voice_session_id, made.generation, reason).catch(() => undefined); // or it is already stopped
      this.set({ userSpeaking: false, micAvailable: false, micMuted: false, micPending: false, micError: null });
      await closing;
    })();
    return this.closing;
  }

  /** Follow the voice-session SSE, resuming from the last cursor if it drops. */
  private follow(view: VoiceSessionView, epoch: number) {
    const abort = new AbortController();
    this.abort = abort;
    void (async () => {
      for (let attempt = 0; attempt <= MAX_STREAM_RETRIES; attempt++) {
        const c = this.state.cursor;
        try {
          await this.api.events(
            view.voice_session_id,
            c ? encodeCursor(view.voice_session_id, c.generation, c.sequence) : null,
            abort.signal,
            (e) => {
              if (epoch !== this.epoch) return;
              attempt = 0;
              this.set(reduceVoiceEvent(this.state, e));
              // The engine ended the session (its worker stopped): leave the room and free the mic.
              const ended = ["error", "resource_shortage", "stopped"].includes(this.state.state);
              if (ended) void this.teardown("error");
            },
          );
        } catch {
          // fall through to retry
        }
        if (abort.signal.aborted || epoch !== this.epoch) return;
        await new Promise((r) => setTimeout(r, 500 * 2 ** attempt));
      }
      if (epoch === this.epoch) {
        this.set({ error: "Lost the voice event stream.", state: "disconnected" });
        void this.teardown("disconnect");
      }
    })();
  }
}
