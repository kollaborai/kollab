// What Settings > Voice shows and changes, for the computer behind this page (#3638). The engine keeps it: GET and PUT
// /voice/settings, and one route each for a model, a voice of one's own and the voiceprint.
import { useCallback, useEffect, useRef, useState } from "react";
import type { EngineApi } from "../api";
import { goesTo, moves, type Download, type VoiceServer } from "./voice-setup";

export type Tone = "casual" | "neutral" | "professional";
export type Thinking = "chat" | "low" | "off";
export type VoiceModel = "parakeet" | "whisper" | "vibevoice" | "kokoro" | "match";
export type VoiceSettings = {
  /** The computer that hears and speaks: its name, what it is ("Darwin" is a Mac), and whether this page's is the one. */
  computer: string;
  system: string;
  here: boolean;
  /** The person picked it, and not Kollab. */
  picked: boolean;
  /** Why it does not answer. Then only what is said about the talk is known: preferences, voices and models are not. */
  away: string | null;
  /** Voice runs on this server, and `computer` is its name (#3685). It has no preferences, voices and models either. */
  server?: VoiceServer;
  preferences: {
    stt_engine: "parakeet" | "whisper";
    tts_engine: "vibevoice" | "kokoro";
    vibevoice_voice: string;
    vibevoice_steps: number;
    vibevoice_cfg: number;
    kokoro_voice: string;
    kokoro_speed: number;
    speaker_gate: boolean;
    speaker_threshold: number;
    context_lines: number;
  };
  voices: { vibevoice: string[]; kokoro: string[] };
  /** The name of a voice of one's own, used in place of the seven. */
  own_voice: string | null;
  instructions: string;
  personality: Tone;
  reasoning: Thinking;
  /** Kollab knows the person's voice. */
  voiceprint: boolean;
  /** Who answers a talk, and where the words go. `job` is the column of Providers that says so. */
  answers: { with: string | null; job: "voice" | "default"; remote: boolean; host: string | null };
  /** `use`: voice switches over to it as soon as it is here. */
  models: Record<VoiceModel, Download & { use: boolean }>;
};
export type VoiceChanges = Partial<
  Omit<VoiceSettings["preferences"], "stt_engine" | "tts_engine"> & Pick<VoiceSettings, "instructions" | "personality" | "reasoning">
>;
/** How far a voiceprint is. "stopped": voice was used somewhere else. */
export type Reading = { state: "preparing" | "reading" | "done" | "stopped" | "error"; detail: string; seconds?: number; target?: number };

/** One setting of the page. What goes wrong with it shows right there. */
export type Place = "voice" | "talk" | "me" | "models";

const POLL_MS = 1000;
const PATH = "/voice/settings";
export const SOUND = { "Content-Type": "application/octet-stream" };
export const reasonOf = (error: unknown) => (error instanceof Error ? error.message : String(error));

function guess(now: VoiceSettings, changes: VoiceChanges): VoiceSettings {
  const { instructions = now.instructions, personality = now.personality, reasoning = now.reasoning, ...speech } = changes;
  const own_voice = speech.vibevoice_voice ? null : now.own_voice; // one of the seven is picked again
  return { ...now, instructions, personality, reasoning, own_voice, preferences: { ...now.preferences, ...speech } };
}

export function useVoiceSettings(api: Pick<EngineApi, "json">) {
  const [settings, setSettings] = useState<VoiceSettings | null>(null);
  const [wrong, setWrong] = useState<{ at: Place | null; line: string } | null>(null);
  const line = useRef(Promise.resolve());
  const waiting = useRef(0);

  /** One after the other, so that each answer holds the changes before it. Only the last answer is shown. */
  const ask = useCallback((at: Place | null, path = PATH, init: RequestInit = {}) => {
    waiting.current += 1;
    line.current = line.current.then(async () => {
      let next: VoiceSettings | null = null;
      try {
        next = await api.json<VoiceSettings>(path, init);
      } catch (error) {
        // A look that failed does not take the place of what went wrong with a change.
        setWrong((now) => (!at && now?.at ? now : { at, line: reasonOf(error) }));
        // The page showed the change at once. Show what is really saved.
        if (at && waiting.current === 1) next = await api.json<VoiceSettings>(PATH).catch(() => null);
      }
      waiting.current -= 1;
      if (next && !waiting.current) setSettings(next);
    });
    return line.current;
  }, [api]);

  useEffect(() => void ask(null), [ask]);
  const busy = !settings || Object.values(settings.models ?? {}).some(moves);
  useEffect(() => {
    if (!busy) return;
    const poll = setInterval(() => { if (!waiting.current && !document.hidden) void ask(null); }, POLL_MS);
    return () => clearInterval(poll);
  }, [busy, ask]);

  return {
    settings,
    wrong,
    /** Something changed on the engine. */
    refresh: useCallback(() => ask(null), [ask]),
    /** Change something, and show it at once. */
    save: useCallback((at: Place, changes: VoiceChanges) => {
      setWrong(null);
      setSettings((now) => now && guess(now, changes));
      return ask(at, PATH, { method: "PUT", body: JSON.stringify(changes) });
    }, [ask]),
    /** Every other change. */
    send: useCallback((at: Place, path: string, method: string, body?: BodyInit) => {
      setWrong(null);
      return ask(at, path, { method, body, ...(body instanceof Blob ? { headers: SOUND } : null) });
    }, [ask]),
  };
}

export const TONES: readonly (readonly [Tone, string, string])[] = [
  ["casual", "Casual", "Okay, the cart total is fixed, tests are all green, we are so good."],
  ["neutral", "Neutral", "The cart total is fixed, and all the tests pass."],
  ["professional", "Professional", "The cart total has been corrected, and every test has passed."],
];
export const THINKING: readonly (readonly [Thinking, string])[] = [["chat", "Same as Chat"], ["low", "Low"], ["off", "Off (Fastest)"]];
export const MODELS: readonly (readonly [VoiceModel, string, string])[] = [
  ["parakeet", "Parakeet v3", "Hears you"],
  ["whisper", "Whisper Base", "Hears you, lighter"],
  ["vibevoice", "VibeVoice", "Speaks"],
  ["kokoro", "Kokoro", "Speaks, lighter and faster"],
  ["match", "Voice Match", "Knows your voice, for Only My Voice"],
];

/** "bf_emma" is Emma. */
export const kokoroName = (id: string) => id[3].toUpperCase() + id.slice(4);

export function modelInUse({ preferences }: VoiceSettings, model: VoiceModel): boolean {
  return model === "match" ? preferences.speaker_gate : preferences.stt_engine === model || preferences.tts_engine === model;
}

/** Who answers, in the words of the Providers page. */
export function answersLine({ answers }: VoiceSettings): string {
  return answers.with ? `with ${answers.with}, your pick in the ${answers.job === "voice" ? "Voice" : "Default"} column` : "with its own model";
}

/** Where the voice goes, from `goesTo`. */
export const voiceLine = (goes: string | null) => (goes ? `Your voice goes to ${goes}.` : "Your voice stays on this computer.");

/** Where the voice and the words go. */
export function whereLine(settings: VoiceSettings, phone: boolean): string {
  const { answers } = settings;
  const goes = goesTo(settings, phone);
  if (!answers.remote && !goes) return "Your voice and your words stay on this computer.";
  return answers.remote ? `${voiceLine(goes)} Only the words go to ${answers.host || "the agent's model"}.` : voiceLine(goes);
}

/** What the page is open on. */
export const thisDevice = (phone: boolean) => (phone ? "phone" : /^Mac/.test(navigator.platform) ? "Mac" : "computer");

/** Which of the person's computers it is, and who picked it (#904). */
export function computerNote({ system, here, picked, server }: VoiceSettings, phone: boolean): string {
  if (server) return server.company ? "a company's service" : "your own server";
  const kind = system === "Darwin" ? "Mac" : "computer";
  const which = here !== false && !phone ? `this ${kind}` : here === false && thisDevice(phone) === kind ? `your other ${kind}` : `your ${kind}`;
  return picked ? which : `${which}, picked by Kollab`;
}
