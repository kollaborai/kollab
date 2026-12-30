// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, it } from "vitest";
import type { EngineApi } from "@/api";
import VoiceSettingsPage from "@/components/panels/VoiceSettingsPage";

const roots: ReturnType<typeof createRoot>[] = [];

afterEach(() => {
  act(() => roots.splice(0).forEach((root) => root.unmount()));
  document.body.innerHTML = "";
});

it("uses computer instead of Mac in desktop microphone and Runs On labels", async () => {
  const settings = {
    computer: "Linux workstation", system: "Linux",
    preferences: {
      stt_engine: "parakeet", tts_engine: "vibevoice", vibevoice_voice: "Carter", vibevoice_steps: 5,
      vibevoice_cfg: 1.5, kokoro_voice: "af_heart", kokoro_speed: 1, speaker_gate: false,
      speaker_threshold: 0.35, context_lines: 10,
    },
    voices: { vibevoice: ["Carter"], kokoro: ["af_heart"] },
    own_voice: null, instructions: "", personality: "casual", reasoning: "chat", voiceprint: false,
    answers: { with: null, job: "default", remote: false, host: null },
    models: Object.fromEntries(["parakeet", "whisper", "vibevoice", "kokoro", "match"].map((name) => [name, { state: "ready", total: 1, downloaded: 1, use: false }])),
  };
  const api = { json: async () => settings };
  const root = createRoot(document.body.appendChild(document.createElement("div")));
  roots.push(root);
  await act(async () => root.render(
    <VoiceSettingsPage api={api as unknown as EngineApi} runsOn={false} onNetwork={() => undefined} onProviders={() => undefined} />,
  ));
  expect(document.body.textContent).toContain("Linux workstationthis computer");
  expect(document.body.textContent).not.toContain("Mac");
});
