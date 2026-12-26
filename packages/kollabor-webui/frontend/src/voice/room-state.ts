import type { VoiceEventEnvelope, VoiceSessionState, VoiceSessionView, VoiceTranscriptChunk } from "./types";

export type VoiceLine = {
  turnId: string;
  transcriptId: string | null;
  speaker: "user" | "assistant";
  revision: number;
  final: boolean;
  text: string;
};

export type VoiceDownload = { model: string; bytesDone: number; bytesTotal: number };

export type VoiceRoomState = {
  /** idle until the user clicks the mic; then follows the engine's state. */
  state: VoiceSessionState;
  detail: string | null;
  retryable: boolean;
  view: VoiceSessionView | null;
  lines: VoiceLine[];
  download: VoiceDownload | null;
  /** The user is speaking right now (LiveKit active speaker). */
  userSpeaking: boolean;
  /** The local microphone is disabled while the voice session remains live. */
  micAvailable: boolean;
  micMuted: boolean;
  micPending: boolean;
  micError: string | null;
  /** Why there is no microphone: it is blocked, the browser will not ask again (denied), or there is none. */
  trouble: "blocked" | "denied" | "missing" | null;
  error: string | null;
  /** Last applied (generation, sequence), for resuming the event stream. */
  cursor: { generation: number; sequence: number } | null;
  /** Incomplete chunks are scoped to this session and discarded on reset. */
  voiceSessionId: string | null;
  pendingTranscripts: Record<string, { count: number; parts: Record<number, string> }>;
};

export const initialRoomState: VoiceRoomState = {
  state: "idle",
  detail: null,
  retryable: false,
  view: null,
  lines: [],
  download: null,
  userSpeaking: false,
  micAvailable: false,
  micMuted: false,
  micPending: false,
  micError: null,
  trouble: null,
  error: null,
  cursor: null,
  voiceSessionId: null,
  pendingTranscripts: {},
};

/** The voice is live: the mic is (or is about to be) open. */
export const isActive = (s: VoiceRoomState) =>
  !["idle", "stopped", "error", "resource_shortage", "disconnected"].includes(s.state);

/**
 * livekit-server listens on this computer's loopback only (voice_livekit.py), so
 * only a page served from this computer can join a room directly. PhoneLink
 * uses an encrypted audio bridge; other remote pages use the /voice toggle.
 */
export const roomReachable = (hostname: string) => ["localhost", "127.0.0.1", "[::1]"].includes(hostname);

const TALKING = new Set<VoiceSessionState>(["hearing", "thinking", "speaking"]);

const str = (v: unknown): string | null => (typeof v === "string" ? v : null);
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);

function applyTranscript(
  lines: VoiceLine[],
  turnId: string | null,
  voiceSessionId: string,
  pending: VoiceRoomState["pendingTranscripts"],
  p: Record<string, unknown>,
): { lines: VoiceLine[]; pending: VoiceRoomState["pendingTranscripts"] } {
  const c = p as unknown as VoiceTranscriptChunk;
  const turn = c.turn_id ?? turnId;
  if (!turn || (c.speaker !== "user" && c.speaker !== "assistant")) return { lines, pending };
  const count = Math.max(1, c.chunk_count ?? 1);
  const transcriptId = c.transcript_id ?? null;
  const key = `${voiceSessionId}:${transcriptId ?? `${turn}:${c.speaker}`}:${c.revision}`;
  const oldParts = pending[key] ?? { count, parts: {} };
  const parts = { ...oldParts.parts, [c.chunk_index ?? 0]: c.display_text_chunk ?? "" };
  const nextPending = { ...pending, [key]: { count, parts } };
  if (Object.keys(parts).length < count) return { lines, pending: nextPending };
  delete nextPending[key];
  const text = Array.from({ length: count }, (_, i) => parts[i] ?? "").join("");
  const at = lines.findIndex((l) =>
    l.turnId === turn && l.speaker === c.speaker &&
    (transcriptId ? l.transcriptId === transcriptId : l.transcriptId === null),
  );
  const line: VoiceLine = { turnId: turn, transcriptId, speaker: c.speaker, revision: c.revision, final: Boolean(c.final), text };
  if (at < 0) return { lines: [...lines, line], pending: nextPending };
  const old = lines[at];
  // A final revision is never replaced; an older revision never wins.
  if (old.final || c.revision < old.revision) return { lines, pending: nextPending };
  return { lines: lines.map((l, i) => (i === at ? line : l)), pending: nextPending };
}

/** Fold one voice-session SSE event into the room state. */
export function reduceVoiceEvent(s: VoiceRoomState, e: VoiceEventEnvelope): VoiceRoomState {
  const changedSession = s.voiceSessionId !== null && s.voiceSessionId !== e.voice_session_id;
  if (s.voiceSessionId === null || changedSession) {
    s = {
      ...s,
      voiceSessionId: e.voice_session_id,
      ...(changedSession ? { lines: [], pendingTranscripts: {} } : {}),
    };
  }
  const cursor = { generation: e.generation, sequence: e.sequence };
  const p = e.payload ?? {};
  switch (e.event) {
    case "voice.state": {
      const said = (str(p.state) as VoiceSessionState | null) ?? s.state;
      // The browser's own join steps outrank a late "ready" from the runtime.
      const joining = s.state === "requesting_permission" || s.state === "connecting";
      const next = said === "ready" && joining ? s.state : said;
      const dl = p.download as Record<string, unknown> | undefined;
      const download =
        next === "downloading_models" && dl
          ? { model: str(dl.model) ?? "model", bytesDone: num(dl.bytes_done) ?? 0, bytesTotal: num(dl.bytes_total) ?? 0 }
          : next === "downloading_models"
            ? s.download
            : null;
      return {
        ...s,
        cursor,
        state: next,
        detail: str(p.detail),
        retryable: p.retryable === true,
        download,
        // A model out of memory ends the session too: its reason shows like an error's. The error that came just
        // before the end is the reason; the end itself only says that the worker stopped.
        error: next === "error" || next === "resource_shortage" ? (s.error ?? str(p.detail) ?? "Voice failed.")
          : TALKING.has(next) ? null : s.error, // a hiccup is over once the talk goes on
      };
    }
    case "voice.transcript": {
      const folded = applyTranscript(
        s.lines,
        e.turn_id,
        e.voice_session_id,
        s.pendingTranscripts,
        p,
      );
      return {
        ...s,
        cursor,
        voiceSessionId: e.voice_session_id,
        lines: folded.lines,
        pendingTranscripts: folded.pending,
      };
    }
    case "voice.error": {
      // Another chat has voice: this talk is over, though its worker takes seconds to close the room.
      const over = p.code === "not_owner";
      return {
        ...s,
        cursor,
        state: over ? "error" : s.state,
        error: str(p.message) ?? "Voice failed.",
        retryable: over || p.retryable === true,
      };
    }
    case "voice.cursor_reset": {
      const snap = p.snapshot as VoiceSessionView | undefined;
      const fresh = p.reason === "generation_changed";
      return {
        ...s,
        cursor: { generation: num(p.current_generation) ?? e.generation, sequence: (num(p.next_sequence) ?? 1) - 1 },
        view: snap ?? s.view,
        state: snap?.state ?? s.state,
        lines: fresh ? [] : s.lines,
        pendingTranscripts: {},
      };
    }
    default:
      return { ...s, cursor };
  }
}

/** The engine's "no speech model yet" state (speech_adapter.map_readiness): a setup step, not a failure. */
export const needsSpeechModel = (error: string | null) => !!error?.includes("needs a speech model on this computer");
