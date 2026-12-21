import { ImportFilled, Microphone2Filled, MicrophoneSlashFilled, StopCircleFilled } from "@aliimam/icons";
import { createContext, useCallback, useContext, useEffect, useMemo, useState, useSyncExternalStore, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import type { EngineApi } from "../api";
import type { VoiceMode } from "../voice-mode";
import { createLiveKitRoom } from "./livekit-room";
import { VoiceRoomController } from "./room-controller";
import { isActive, isInterrupting, needsSpeechModel, remoteNotice, roomReachable, type VoiceRoomState } from "./room-state";
import { voiceApi } from "./voice-api";
import { createPhoneAudio, phoneCallTransport } from "./phone-audio";
import type { PhoneTransport } from "../phonelink/phone-transport";
import { inPhoneApp } from "../utils/page-route";

type Readiness = { state: string; detail: string | null };
type Ctx = { api: EngineApi; controller: VoiceRoomController; sessionId: string; readiness: Readiness | null; checkReadiness: () => void };
const VoiceRoomContext = createContext<Ctx | null>(null);

/** One LiveKit voice room for the open chat; leaving the chat stops it. */
export function VoiceRoomProvider({
  api,
  sessionId,
  children,
}: {
  api: EngineApi;
  sessionId: string;
  children: ReactNode;
}) {
  const [readiness, setReadiness] = useState<Readiness | null>(null);
  const [check, setCheck] = useState(0);
  const checkReadiness = useCallback(() => setCheck((n) => n + 1), []);
  const base = useMemo(
    () => {
      const callPacket = (window as Window & { __KOLLAB_PHONE_CALL__?: PhoneTransport["callPacket"] }).__KOLLAB_PHONE_CALL__;
      const phoneAudio = inPhoneApp(window.location.pathname)
        ? createPhoneAudio({
            checkAvailable: () => { if (!callPacket) throw new Error("Phone voice needs an updated PhoneLink connection service."); },
            transport: phoneCallTransport({ callPacket: callPacket ?? (async () => { throw new Error("PhoneLink is disconnected."); }) }),
          })
        : undefined;
      return { api, controller: new VoiceRoomController(voiceApi(api), createLiveKitRoom, phoneAudio), sessionId };
    },
    [api, sessionId],
  );
  useEffect(() => () => void base.controller.stop("session_switch"), [base]);
  useEffect(() => {
    let cancelled = false;
    setReadiness(null);
    void api.json<Readiness>("/voice/readiness").then(
      (status) => { if (!cancelled) setReadiness(status); },
      () => { if (!cancelled) setReadiness({ state: "error", detail: "Could not check voice readiness. Check the connection and try again." }); },
    );
    return () => { cancelled = true; };
  }, [api, sessionId, check]);
  const value = useMemo(() => ({ ...base, readiness, checkReadiness }), [base, readiness, checkReadiness]);
  return <VoiceRoomContext.Provider value={value}>{children}</VoiceRoomContext.Provider>;
}

const NO_SUBSCRIBE = () => () => undefined;

const REACHABLE = typeof window !== "undefined" &&
  (roomReachable(window.location.hostname) || inPhoneApp(window.location.pathname));

export function useVoiceRoom() {
  const ctx = useContext(VoiceRoomContext);
  const room = useSyncExternalStore(
    ctx?.controller.subscribe ?? NO_SUBSCRIBE,
    () => ctx?.controller.getState() ?? null,
  );
  return { ctx, room };
}

const LABEL: Record<string, string> = {
  starting: "Starting",
  ready: "Ready",
  requesting_permission: "Waiting For Mic",
  connecting: "Connecting",
  listening: "Listening",
  hearing: "Hearing",
  thinking: "Thinking",
  speaking: "Speaking",
  stopping: "Stopping",
  disconnected: "Disconnected",
  downloading_models: "Downloading Models",
  resource_shortage: "Low On Resources",
  degraded: "Degraded",
  error: "Error",
};

/**
 * Select Parakeet v3 for this device (the same save as Settings → Voice), then
 * start voice again: that start downloads and installs it.
 */
function InstallSpeechModelButton({ ctx }: { ctx: Ctx }) {
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);
  const install = async () => {
    setBusy(true);
    setFailed(null);
    try {
      const saved = await ctx.api.panelAction(ctx.sessionId, "voice", "save", {
        target: "device",
        changes: { stt_engine: "parakeet" },
      });
      if (!saved.ok) throw new Error(saved.errors?.stt_engine ?? saved.message ?? "Could not select Parakeet v3.");
      void ctx.controller.start(ctx.sessionId, null);
    } catch (reason) {
      setFailed(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="flex min-w-0 flex-wrap items-center gap-2">
      <Button type="button" size="sm" disabled={busy} title="Parakeet v3" onClick={() => void install()}>
        <ImportFilled aria-hidden="true" />
        {busy ? "Installing…" : "Install speech model (2.5 GB, one time)"}
      </Button>
      {failed ? <span className="text-destructive">{failed}</span> : null}
    </div>
  );
}

const seconds = (ms: number | null) => (ms == null ? null : `${(ms / 1000).toFixed(1)}s`);

export const mb = (bytes: number) => `${(bytes / 1_048_576).toFixed(0)} MB`;

/** A visible and keyboard accessible local microphone control. */
export function VoiceMicrophoneControl({
  muted,
  pending = false,
  onToggle,
}: {
  muted: boolean;
  pending?: boolean;
  onToggle: () => void;
}) {
  return (
    <div className="flex items-center gap-1">
      <Button
        type="button"
        size="xs"
        variant="ghost"
        aria-label="Microphone"
        aria-pressed={muted}
        disabled={pending}
        onClick={onToggle}
      >
        {muted ? <MicrophoneSlashFilled aria-hidden="true" /> : <Microphone2Filled aria-hidden="true" />}
        {muted ? "Unmute microphone" : "Mute microphone"}
      </Button>
      <span role="status" aria-live="polite" className="text-foreground">
        {muted ? "Microphone muted" : "Microphone on"}
      </span>
    </div>
  );
}

/** Latency readout: only the stages the engine measured. */
export function latencyText(room: VoiceRoomState): string {
  const l = room.latency;
  if (!l) return "";
  const stages: [string, number | null][] = [
    ["Hear", l.stt_ms],
    ["Think", l.llm_first_token_ms],
    ["Speak", l.first_audio_ms],
    ["Total", l.total_turn_ms],
  ];
  return stages.flatMap(([name, ms]) => (ms == null ? [] : [`${name} ${seconds(ms)}`])).join(" · ");
}

/** The room is live in this browser, so the chat follows its turns to the bottom. */
export function useVoiceRoomLive(): boolean {
  const { room } = useVoiceRoom();
  return REACHABLE && !!room && isActive(room);
}

/**
 * The room as the composer mic sees it: the mic starts the room in this browser
 * (the phone's mic on a phone), the listening mic stops it.
 */
export function useRoomVoiceMode(): VoiceMode | null {
  const { ctx, room } = useVoiceRoom();
  return useMemo(() => {
    if (!ctx || !room || !REACHABLE) return null;
    const on = isActive(room);
    return {
      pending: room.state === "starting" || room.state === "stopping" || (!on && ctx.readiness?.state !== "ready"),
      error: null,
      on,
      toggle: () => { if (on) void ctx.controller.stop(); else if (ctx.readiness?.state === "ready") void ctx.controller.start(ctx.sessionId, null); },
      activity: null,
    };
  }, [ctx, room]);
}

/**
 * The voice room strip above the composer while a room is up: state, talk-over
 * indicator, model download, latency, the remote-LLM notice and a stop button.
 * The composer mic starts it.
 */
export function VoiceRoomBar() {
  const { ctx, room } = useVoiceRoom();
  if (!ctx || !room || !REACHABLE) return null;
  const active = isActive(room);
  if (!active && ctx.readiness?.state !== "ready") {
    return (
      <div data-slot="aui_voice-readiness" className="flex flex-wrap items-center gap-2 px-1 text-xs text-muted-foreground" role="status">
        <span>{ctx.readiness?.detail ?? "Checking voice readiness…"}</span>
        {ctx.readiness ? <Button type="button" size="sm" onClick={ctx.checkReadiness}>Check again</Button> : null}
      </div>
    );
  }
  if (!active && !room.error) return null;
  const notice = remoteNotice(room, inPhoneApp(window.location.pathname));
  // A fixable setup step reads as a notice with a button, not as a red error.
  const setupStep = !active && needsSpeechModel(room.error);
  const interrupting = isInterrupting(room);
  const dl = room.download;
  const latency = latencyText(room);
  return (
    <div data-slot="aui_voice-room" className="flex min-w-0 flex-col gap-1 px-1 text-xs text-muted-foreground">
      <div className="flex min-w-0 items-center gap-2">
        {active ? (
          <>
            <VoiceMicrophoneControl
              muted={room.micMuted}
              pending={!room.micAvailable || room.micPending || room.state === "stopping"}
              onToggle={() => void ctx.controller.toggleMicrophone()}
            />
            <button
              type="button"
              // Enabled while starting: a first start installs voice for minutes.
              disabled={room.state === "stopping"}
              aria-label="Stop voice room"
              title="Stop Voice"
              onClick={() => void ctx.controller.stop()}
              className="flex size-7 shrink-0 items-center justify-center rounded-full text-destructive hover:bg-muted disabled:opacity-50"
            >
              <StopCircleFilled className="size-3.5 fill-current" />
            </button>
          </>
        ) : null}
        {active || (room.error && !setupStep) ? (
          <>
            <span className="shrink-0 font-medium text-foreground" data-slot="aui_voice-room-state">
              {interrupting ? "Interrupting" : (LABEL[room.state] ?? room.state)}
            </span>
            {room.bargedIn && !interrupting ? <span className="shrink-0">Interrupted</span> : null}
            {dl ? (
              <span className="min-w-0 overflow-hidden text-ellipsis whitespace-nowrap" data-slot="aui_voice-room-download">
                {dl.model} {mb(dl.bytesDone)}
                {dl.bytesTotal ? ` of ${mb(dl.bytesTotal)}` : ""}
              </span>
            ) : null}
            {latency ? (
              // Wraps between stages, never inside one, so a narrow composer shows them all.
              <span className="flex min-w-0 flex-wrap gap-x-1" data-slot="aui_voice-room-latency">
                {latency.split(" · ").map((stage, index) => (
                  <span key={stage} className="whitespace-nowrap">
                    {index ? `· ${stage}` : stage}
                  </span>
                ))}
              </span>
            ) : null}
          </>
        ) : null}
      </div>
      {active && room.detail && !dl ? (
        // What a start is doing: on first use, installing voice support.
        <div role="status" data-slot="aui_voice-room-detail">
          {room.detail}
        </div>
      ) : null}
      {room.error ? (
        setupStep ? (
          <div role="note" data-slot="aui_voice-room-setup">
            {room.error}
          </div>
        ) : (
          <div role="alert" className="text-destructive">
            {room.error}
          </div>
        )
      ) : null}
      {room.micError ? <div role="alert" className="text-destructive">{room.micError}</div> : null}
      {setupStep ? (
        inPhoneApp(window.location.pathname)
          ? <div role="note">Install the speech model in Voice settings on your computer, then try again.</div>
          : <InstallSpeechModelButton ctx={ctx} />
      ) : null}
      {active && notice ? (
        <div role="note" data-slot="aui_voice-room-remote">
          {notice}
        </div>
      ) : null}
    </div>
  );
}
