// What the microphone in the message box shows, worked out from the voice room (#3627). No React in here.
import { isActive, type VoiceRoomState } from "./room-state";
import type { VoiceSessionView } from "./types";
import { size } from "./voice-setup";

export type MicrophoneLook = "off" | "setup" | "starting" | "on" | "muted";

/** The microphone as the message box draws it. */
export type Microphone = {
  look: MicrophoneLook;
  /** How much of the first setup is downloaded, 0 to 1. Null spins the ring. */
  share: number | null;
  /** The setup is paused, or something stopped it. */
  waits?: boolean;
  /** The person is talking: the glow follows their voice. */
  talking: boolean;
  /** What a press does now. Null while there is nothing to press. */
  press: { does: "talk" | "setup" | "mute" | "unmute" | "off"; run: () => void } | null;
  /** The X. Null while voice is off, and where the microphone itself turns voice off. */
  turnOff: (() => void) | null;
  /** How loud the person is right now, 0 to 1. */
  level: () => number;
  /** The text of the Talk card. */
  about: string;
};

export function microphoneLook(room: VoiceRoomState): MicrophoneLook {
  if (!isActive(room) || room.state === "stopping") return "off";
  // Green means Kollab hears you, so it waits for the microphone, not for the engine's word.
  if (!room.micAvailable) return "starting";
  return room.micMuted ? "muted" : "on";
}

export function setupShare({ download }: VoiceRoomState): number | null {
  return download && download.bytesTotal > 0 ? Math.min(1, download.bytesDone / download.bytesTotal) : null;
}

/** What the agent's face does in a talk. It keeps talking until the sound ends, also after the text is done. */
export function voiceFace(room: VoiceRoomState): "thinking" | "speaking" | null {
  return room.state === "thinking" || room.state === "speaking" ? room.state : null;
}

/** How loud a stretch of sound is: a quiet room is 0, somebody close to the microphone about 1. */
export function loudness(samples: Float32Array): number {
  let sum = 0;
  for (const sample of samples) sum += sample * sample;
  const decibels = 10 * Math.log10(sum / samples.length || 1e-10);
  return Math.min(1, Math.max(0, (decibels + 50) / 40));
}

/** Where the voice and the words go. The engine says so with the first talk. */
export function talkLine(view: VoiceSessionView | null, phone: boolean): string {
  if (!view) return "Talk instead of typing. The first time, Kollab sets voice up for you.";
  if (!view.remote_llm && !phone) return "Talk instead of typing. Your voice and your words stay on this computer.";
  const voice = phone ? "Your voice goes to your own computer and stays there." : "Your voice stays on this computer.";
  const words = view.remote_llm ? ` Only the words go to ${view.remote_llm_host || "the agent's model"}.` : "";
  return `Talk instead of typing. ${voice}${words}`;
}

export type VoiceNotice = {
  line: string;
  /** The one button that fixes it. Null when there is nothing to press. */
  button: string | null;
  does: "start" | "toggle" | "allow" | null;
  /** The engine's own words, for whoever hovers the line. */
  why?: string;
};

/** Why the browser gives no microphone, and the button that helps. */
export function microphoneTrouble(trouble: NonNullable<VoiceRoomState["trouble"]>, phone: boolean): { line: string; button: string } {
  if (trouble === "blocked") return { line: "The microphone is blocked.", button: "Allow Microphone" };
  if (trouble === "missing") return { line: "No microphone found.", button: "Try Again" };
  return {
    line: phone ? "Turn the microphone on for Kollab in your phone's settings."
      : "Press the icon next to the address, then switch the microphone on.",
    button: "Try Again",
  };
}

/** One line and one button for what went wrong; null while all is well. */
export function voiceNotice(room: VoiceRoomState, phone = false): VoiceNotice | null {
  const { error, trouble, instead } = room;
  const again = isActive(room) ? "toggle" : "start";
  if (trouble) return { ...microphoneTrouble(trouble, phone), does: trouble === "blocked" ? "allow" : again };
  if (room.micError) return { line: "The microphone did not switch.", button: "Try Again", does: "toggle", why: room.micError };
  // Whoever has said something already knows that Kollab hears them.
  if (!error && instead && isActive(room) && !room.lines.length) {
    return { line: `${instead.wanted} is not connected. Kollab hears you with ${instead.used}.`, button: null, does: null };
  }
  if (!error) return null;
  if (isActive(room)) return { line: error, button: null, does: null };
  if (/active in another chat|room was replaced|newer voice activation/i.test(error)) return { line: "Voice is on in another chat.", button: "Use It Here", does: "start" };
  if (/apple silicon/i.test(error)) return { line: "Voice cannot run on this computer.", button: null, does: null, why: error };
  if (room.state === "resource_shortage") {
    return { line: "This computer ran out of memory.", button: "Start Again", does: "start", why: error };
  }
  const setup = /^Voice setup failed: (.+)$/s.exec(error);
  if (setup) return { line: setup[1], button: "Try Again", does: "start" };
  return { line: "Voice stopped.", button: "Start Again", does: "start", why: error };
}

/** The engine names its setup steps in words: "Installing voice support", "Downloading voice, 1.2 of 5.0 GB", "vibevoice / model.safetensors". */
const SETS_UP = /^(Installing|Downloading) |^\S+ \/ /;

/** What a first start is setting up. Null when everything is on the computer: the turning ring says enough. */
export function setupLine({ download, detail }: VoiceRoomState): string | null {
  if (download?.bytesTotal) return `Setting up voice: ${size(download.bytesDone)} of ${size(download.bytesTotal)}.`;
  return SETS_UP.test(detail ?? "") ? "Setting up voice. The first time takes a few minutes." : null;
}
