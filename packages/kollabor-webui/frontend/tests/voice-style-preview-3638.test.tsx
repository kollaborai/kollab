// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, describe, expect, it, vi } from "vitest";
import VoiceSettingsPage from "@/components/panels/VoiceSettingsPage";
import type { VoiceSettings } from "@/voice/voice-settings";

const mocks = vi.hoisted(() => ({ page: null as any }));

vi.mock("@/voice/voice-settings", async (importOriginal) => ({
  ...await importOriginal<typeof import("@/voice/voice-settings")>(),
  useVoiceSettings: () => mocks.page,
}));
vi.mock("@/voice/setup-ring", () => ({ Bar: () => null, useVoiceSetup: () => ({ setup: null }) }));
vi.mock("@/voice/voice-room", () => ({ REACHABLE: false, allowMicrophone: vi.fn() }));
vi.mock("@/voice/voice-names", () => ({
  Unpicked: () => null,
  VoiceNames: () => null,
  VOICES: [],
  useSound: () => ({ playing: null, failed: false, play: vi.fn(), element: null }),
}));

const model = { state: "ready" as const, problem: null, downloaded: 1, total: 1, use: false };
const settings: VoiceSettings = {
  computer: "devbox",
  preferences: {
    stt_engine: "parakeet", tts_engine: "kokoro", vibevoice_voice: "Carter", vibevoice_steps: 5, vibevoice_cfg: 1.5,
    kokoro_voice: "af_heart", kokoro_speed: 1, speaker_gate: false, speaker_threshold: 0.35, context_lines: 10,
  },
  voices: { vibevoice: ["Carter"], kokoro: ["af_heart"] },
  own_voice: null, instructions: "Keep it short.", personality: "casual", reasoning: "chat", voiceprint: false,
  answers: { with: "Quick Talk", job: "voice", remote: false, host: "devbox" },
  models: { parakeet: model, whisper: model, vibevoice: model, kokoro: model, match: model },
};

describe("speaking style examples", () => {
  afterEach(() => {
    document.body.innerHTML = "";
    vi.unstubAllGlobals();
  });

  it.each([
    ["Kokoro", { ...settings, preferences: { ...settings.preferences, tts_engine: "kokoro" as const } }],
    ["a custom voice", { ...settings, preferences: { ...settings.preferences, tts_engine: "vibevoice" as const }, own_voice: "studio" }],
  ])("plays the example when %s speaks", async (_name, pageSettings) => {
    const speak = vi.fn();
    class Utterance { constructor(public text: string) {} }
    vi.stubGlobal("speechSynthesis", { cancel: vi.fn(), speak });
    vi.stubGlobal("SpeechSynthesisUtterance", Utterance);
    const save = vi.fn();
    mocks.page = { settings: pageSettings, wrong: null, save, send: vi.fn(), refresh: vi.fn() };
    const root = createRoot(document.body.appendChild(document.createElement("div")));
    await act(async () => root.render(
      <VoiceSettingsPage api={{} as never} models={false} onModels={() => undefined} onProviders={() => undefined} />,
    ));
    const neutral = [...document.querySelectorAll("button")].find((button) => button.textContent?.includes("Neutral"));
    expect(neutral).toBeTruthy();
    await act(async () => neutral!.click());
    expect(save).toHaveBeenCalledWith("talk", { personality: "neutral" });
    expect(speak).toHaveBeenCalledOnce();
    act(() => root.unmount());
  });
});
