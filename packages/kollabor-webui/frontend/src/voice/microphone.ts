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

/** The computer that hears and speaks is out of reach, and the talk looks for it (#904). */
const looksForIt = (room: VoiceRoomState) => room.state === "starting" && /^Looking for /.test(room.detail ?? "");

export function microphoneLook(room: VoiceRoomState): MicrophoneLook {
  if (!isActive(room) || room.state === "stopping") return "off";
  // Green means Kollab hears you, so it waits for the microphone, not for the engine's word.
  if (!room.micAvailable || looksForIt(room)) return "starting";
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

/** Where the voice and the words go. The engine says so with the first talk. `goes`: what `goesTo` says of the voice. */
export function talkLine(view: VoiceSessionView | null, phone: boolean, goes: string | null = null): string {
  if (!view) return "Talk instead of typing. The first time, Kollab sets voice up for you.";
  if (!view.remote_llm && !phone && !goes) return "Talk instead of typing. Your voice and your words stay on this computer.";
  const voice = goes ? `Your voice goes to ${goes}.`
    : phone ? "Your voice goes to your own computer and stays there." : "Your voice stays on this computer.";
  const words = view.remote_llm ? ` Only the words go to ${view.remote_llm_host || "the agent's model"}.` : "";
  return `Talk instead of typing. ${voice}${words}`;
}

export type VoiceNotice = {
  line: string;
  /** The one button that fixes it. Null when there is nothing to press. */
  button: string | null;
  does: "start" | "toggle" | "allow" | "choose" | null;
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

/** The engine's answer when the press was faster than the page's own look at the setup: the page then shows the setup. */
export const NOT_SET_UP = "Voice is not set up yet.";

/** What the engine says about the computer that hears and speaks, and the button that helps (#904). */
const ABOUT_THE_COMPUTER: [RegExp, string, VoiceNotice["does"]][] = [
  [/^Voice cannot run on this computer\.$/, "Choose Where It Runs", "choose"],
  [/ Voice runs there\.$| use its voice\.$| needs a newer Kollab\.$/, "Change", "choose"],
  [/ does not answer( any more)?\.$/, "Start Again", "start"],
  [/ Type it again\.$/, "Change", "choose"], // the key of a server (#3685)
];

/** The engine's words on a phone: the computer it speaks of is not the one in the hand. */
export const onPhone = (line: string) => line.replace(/\b(t)his computer\b/gi, (_, t) => `${t === "T" ? "Your" : "your"} computer`);

/** One line and one button for what went wrong; null while all is well. `other`: a computer elsewhere hears and speaks. */
export function voiceNotice(room: VoiceRoomState, phone = false, other: string | null = null): VoiceNotice | null {
  const { error, trouble, instead } = room;
  const again = isActive(room) ? "toggle" : "start";
  if (trouble) return { ...microphoneTrouble(trouble, phone), does: trouble === "blocked" ? "allow" : again };
  if (room.micError) return { line: "The microphone did not switch.", button: "Try Again", does: "toggle", why: room.micError };
  // Whoever has said something already knows that Kollab hears them.
  if (!error && instead && isActive(room) && !room.lines.length) {
    return { line: `${instead.wanted} is not connected. Kollab hears you with ${instead.used}.`, button: null, does: null };
  }
  if (!error) return null;
  if (isActive(room) || error === NOT_SET_UP) return { line: error, button: null, does: null };
  if (/active in another chat|room was replaced|newer voice activation/i.test(error)) return { line: "Voice is on in another chat.", button: "Use It Here", does: "start" };
  const [, button, does] = ABOUT_THE_COMPUTER.find(([says]) => says.test(error)) ?? [];
  if (button && does) return { line: phone ? onPhone(error) : error, button, does };
  if (room.state === "resource_shortage") {
    return { line: `${other ?? "This computer"} ran out of memory.`, button: "Start Again", does: "start", why: error };
  }
  const setup = /^Voice setup failed: (.+)$/s.exec(error);
  if (setup) return { line: setup[1], button: "Try Again", does: "start" };
  return { line: "Voice stopped.", button: "Start Again", does: "start", why: error };
}

/** The engine names its setup steps in words: "Installing voice support", "Downloading voice, 1.2 of 5.0 GB", "vibevoice / model.safetensors". */
const SETS_UP = /^(Installing|Downloading) |^\S+ \/ /;

/** What a talk waits for. Null when everything is on the computer: the turning ring says enough. */
export function setupLine(room: VoiceRoomState): string | null {
  const { download, detail } = room;
  if (looksForIt(room)) return `${detail}.`;
  if (download?.bytesTotal) return `Setting up voice: ${size(download.bytesDone)} of ${size(download.bytesTotal)}.`;
  return SETS_UP.test(detail ?? "") ? "Setting up voice. The first time takes a few minutes." : null;
}
