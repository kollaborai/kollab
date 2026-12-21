import { createElement, useState } from "react";
import { createRoot } from "react-dom/client";
import type { EngineApi } from "../src/api";
import { VoiceRoomBar, VoiceRoomProvider, useVoiceRoom } from "../src/voice/voice-room";
import "../src/styles.css";

type VoiceRoomProofState = {
  streamCalls: number;
  streamDrops: number;
  roomConnected: boolean;
  microphoneEnabled: boolean;
};

declare global {
  interface Window {
    __voiceRoom2096Proof: VoiceRoomProofState;
  }
}

const view = {
  voice_session_id: "voice-proof-session",
  control_session_id: "voice-proof-control",
  conversation_session_id: "voice-proof-control",
  agent_id: "proof-agent",
  thread_id: null,
  voice_provider_profile_id: "proof-profile",
  voice_prompt_revision: "proof-revision",
  state: "ready",
  generation: 1,
  detail: null,
  retryable: false,
} as const;

const ticket = {
  voice_session_id: view.voice_session_id,
  generation: view.generation,
  room_name: "voice-proof-room",
  livekit_url: "ws://127.0.0.1:1",
  participant_token: "proof-token",
  expires_at_utc_ms: Date.now() + 60_000,
};

const api = {
  json: async (url: string, init?: RequestInit) => {
    if (url === "/voice/readiness") return { state: "ready", detail: "ready" };
    if (url.endsWith("/voice")) return view;
    if (url.endsWith("/join")) return ticket;
    if (init?.method === "DELETE") return view;
    throw new Error(`Unexpected voice proof request: ${url}`);
  },
  request: async (_url: string, init?: RequestInit) => {
    const proof = window.__voiceRoom2096Proof;
    const call = ++proof.streamCalls;
    const event = {
      schema_version: 1,
      event_id: String(call),
      event: "voice.state",
      voice_session_id: view.voice_session_id,
      turn_id: null,
      generation: view.generation,
      sequence: call,
      occurred_at_utc_ms: Date.now(),
      payload: { state: "listening" },
    };
    const frame = new TextEncoder().encode(`id: ${call}\ndata: ${JSON.stringify(event)}\n\n`);
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(frame);
        if (call <= 6) {
          proof.streamDrops++;
          controller.close();
        } else {
          init?.signal?.addEventListener("abort", () => controller.close(), { once: true });
        }
      },
    });
    return new Response(body, { status: 200, headers: { "Content-Type": "text/event-stream" } });
  },
} as unknown as EngineApi;

function VoiceRoomProof() {
  const { ctx } = useVoiceRoom();
  const [started, setStarted] = useState(false);
  const start = () => {
    if (!ctx || started) return;
    setStarted(true);
    void ctx.controller.start(ctx.sessionId, null);
  };

  return createElement(
    "main",
    { className: "min-h-screen bg-background p-8 text-foreground" },
    createElement(
      "section",
      { className: "mx-auto flex max-w-xl flex-col gap-4 rounded-lg bg-card p-6" },
      createElement("h1", { className: "text-base font-semibold" }, "Voice room"),
      !started
        ? createElement(
            "button",
            {
              type: "button",
              className: "w-fit rounded-md bg-primary px-3 py-2 text-sm text-primary-foreground",
              onClick: start,
            },
            "Start voice",
          )
        : null,
      createElement(VoiceRoomBar),
    ),
  );
}

const root = document.getElementById("root");
if (!root) throw new Error("Voice room proof root is missing.");
createRoot(root).render(
  createElement(VoiceRoomProvider, { api, sessionId: "voice-proof-control" }, createElement(VoiceRoomProof)),
);
