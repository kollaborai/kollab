import { createRoot } from "react-dom/client";
import type { EngineApi, PanelActionResult, PanelField, PanelForm, Session } from "../src/api";
import { PanelHost } from "../src/components/panels/PanelHost";
import "../src/styles.css";

declare global {
  interface Window {
    __voiceprint3165Proof: { calls: string[]; progressSeconds: number[]; advanceTo24: boolean };
  }
}

const proof = window.__voiceprint3165Proof;
const passage =
  "On quiet mornings I make coffee, open the window and listen to the birds. " +
  "Then I check my notes, fix whatever broke overnight and plan the day. My " +
  "favorite lunch is a warm bowl of soup with fresh bread. In the evening we " +
  "walk the dog past the park, talk about the weather, and watch the sky turn " +
  "orange, purple and gray before it gets dark. On weekends I drive to the lake " +
  "with a thermos of tea and a good book. The water is cold, but the view is " +
  "worth the trip, and nobody asks me for anything until the sun goes down. I " +
  "always bring a jacket, because the wind picks up around five.";

const panel = (voiceprint: PanelField, poll = false): PanelForm => ({
  panel: "voice",
  kind: "form",
  title: "Voice Configuration",
  sections: [{
    id: "filters",
    title: "Echo and Speaker",
    fields: [
      { path: "speaker_gate", type: "checkbox", label: "Speaker Gate", value: false, editable: true },
      {
        path: "speaker_threshold",
        type: "slider",
        label: "Speaker Threshold",
        value: 0.45,
        min_value: 0,
        max_value: 1,
        step: 0.01,
        editable: true,
      },
      voiceprint,
    ],
  }],
  actions: [{ id: "save", label: "Save for This Device", targets: ["device"] }],
  ...(poll ? { poll: { action: "voiceprint_progress", every_s: 1 } } : {}),
});

const idle = panel({
  path: "voiceprint",
  type: "label",
  label: "Voiceprint",
  value: "None yet",
  help: "Made from 30 seconds of you reading aloud. Only the voiceprint is kept, never the audio.",
  editable: false,
  actions: [{ id: "record_voiceprint", label: "Record Voiceprint" }],
});

function recording(seconds: number): PanelForm {
  return panel({
    path: "voiceprint",
    type: "label",
    label: "Voiceprint",
    value: `Recording: ${seconds} of 30 seconds`,
    progress: seconds / 30,
    help: "Read this aloud, alone in a quiet room. It stops by itself. Nothing you read reaches the agent.",
    body: passage,
    editable: false,
    actions: [{ id: "cancel_voiceprint", label: "Cancel" }],
  }, true);
}

const api = {
  getPanel: async () => idle,
  panelAction: async (_sessionId: string, _name: string, action: string): Promise<PanelActionResult> => {
    proof.calls.push(action);
    if (action === "record_voiceprint") return { ok: true, panel: recording(0) };
    if (action === "voiceprint_progress") {
      const seconds = proof.advanceTo24 ? 24 : 12;
      proof.progressSeconds.push(seconds);
      return { ok: true, panel: recording(seconds) };
    }
    return { ok: false, message: `Unexpected panel action: ${action}` };
  },
} as unknown as EngineApi;

document.documentElement.classList.add("dark");
document.body.classList.add("bg-background", "text-foreground");
const rootElement = document.getElementById("root");
if (!rootElement) throw new Error("Voiceprint proof root is missing.");

const session = { session_id: "voiceprint-proof-session", workspace: "/voiceprint-proof" } as Session;
createRoot(rootElement).render(
  <main className="h-dvh min-h-0 bg-background text-foreground">
    <PanelHost
      api={api}
      session={session}
      profiles={[]}
      open
      onOpenChange={() => undefined}
      tab="voice"
      onTabChange={() => undefined}
      intent={null}
      onChanged={() => undefined}
      onSessionUpdated={() => undefined}
    />
  </main>,
);
