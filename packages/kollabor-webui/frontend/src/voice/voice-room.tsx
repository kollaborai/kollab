import { createContext, useContext, useEffect, useMemo, useState, useSyncExternalStore, type ReactNode } from "react";
import type { EngineApi } from "../api";
import { createLiveKitRoom } from "./livekit-room";
import {
  microphoneLook, NOT_SET_UP, setupLine, setupShare, talkLine, voiceFace, voiceNotice, type Microphone,
} from "./microphone";
import { VoiceRoomController } from "./room-controller";
import { isActive, roomReachable } from "./room-state";
import { voiceApi } from "./voice-api";
import { useVoiceSetup } from "./setup-ring";
import { VoiceNoticeLine } from "./voice-buttons";
import { elsewhere, goesTo, ringShare, setupPending, trouble } from "./voice-setup";
import { createPhoneAudio, phoneCallTransport } from "./phone-audio";
import type { PhoneTransport } from "../phonelink/phone-transport";
import { inPhoneApp } from "../utils/page-route";

type Ctx = { api: EngineApi; controller: VoiceRoomController; sessionId: string };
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
  const value = useMemo(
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
  useEffect(() => () => void value.controller.stop("session_switch"), [value]);
  const { setup } = useVoiceSetup();
  useEffect(() => setup?.chat(() => void value.controller.start(sessionId, null)), [setup, value, sessionId]);
  return <VoiceRoomContext.Provider value={value}>{children}</VoiceRoomContext.Provider>;
}

const NO_SUBSCRIBE = () => () => undefined;

/** Whether this page can hold a talk: with the microphone of its own computer, or of the phone. */
export const REACHABLE = typeof window !== "undefined" &&
  (roomReachable(window.location.hostname) || inPhoneApp(window.location.pathname));

export function useVoiceRoom() {
  const ctx = useContext(VoiceRoomContext);
  const room = useSyncExternalStore(
    ctx?.controller.subscribe ?? NO_SUBSCRIBE,
    () => ctx?.controller.getState() ?? null,
  );
  return { ctx, room };
}

/** The room is live in this browser, so the chat follows its turns to the bottom. */
export function useVoiceRoomLive(): boolean {
  const { room } = useVoiceRoom();
  return REACHABLE && !!room && isActive(room);
}

/** What the agent's face does while it talks with you. */
export function useVoiceFace(): "thinking" | "speaking" | null {
  const ctx = useContext(VoiceRoomContext);
  return useSyncExternalStore(ctx?.controller.subscribe ?? NO_SUBSCRIBE, () => {
    const room = ctx?.controller.getState();
    return room ? voiceFace(room) : null;
  });
}

/** The microphone in the message box, for a page that can reach the voice room. It is this browser's, or the phone's. */
export function useMicrophone(): Microphone | null {
  const { ctx, room } = useVoiceRoom();
  const { setup, status } = useVoiceSetup();
  return useMemo(() => {
    if (!ctx || !room || !REACHABLE) return null;
    const { controller, sessionId } = ctx;
    const look = microphoneLook(room);
    if (look === "off" && setup && status && setupPending(status)) {
      // Voice is not on the computer yet: the press opens its setup, and the ring shows how far that is (#2976).
      const begun = status.state !== "needed";
      return {
        look: begun ? "setup" : "off",
        share: ringShare(status),
        waits: trouble(status) !== null,
        talking: false,
        press: { does: begun ? "setup" : "talk", run: setup.open },
        turnOff: null,
        level: controller.level,
        about: talkLine(null, inPhoneApp(window.location.pathname)),
      };
    }
    return {
      look,
      share: setupShare(room),
      talking: look === "on" && (room.userSpeaking || room.state === "hearing"),
      press:
        look === "starting" ? null
        // Where voice cannot run, the engine says so. It looks for another computer first.
        : look === "off" ? { does: "talk", run: () => void controller.start(sessionId, null) }
        : { does: look === "on" ? "mute" : "unmute", run: () => void controller.toggleMicrophone() },
      turnOff: look === "off" ? null : () => void controller.stop(),
      level: controller.level,
      about: talkLine(room.view, inPhoneApp(window.location.pathname), status && goesTo(status, false)),
    };
  }, [ctx, room, setup, status]);
}

/** Ask for the microphone once more. `again` says whether the answer stayed no; then `denied` says where to change it. */
export async function allowMicrophone(again: () => Promise<boolean>, denied: () => void) {
  // Kollab.app has the Mac's own page for it; macOS never asks a second time.
  const settings = (window as Window & { kollabDesktop?: { microphone?: string } }).kollabDesktop?.microphone;
  if (settings) {
    window.location.href = settings;
    return;
  }
  const asked = await navigator.permissions?.query({ name: "microphone" as PermissionName }).catch(() => null);
  if (asked?.state === "denied" || (await again())) denied();
}

/** What went wrong, or what a first start is setting up: one line above the message. Whoever types on is done with it. */
export function VoiceNotice({ typed }: { typed: string }) {
  const { ctx, room } = useVoiceRoom();
  const { setup, status } = useVoiceSetup();
  const controller = ctx?.controller;
  useEffect(() => {
    if (typed) controller?.forget();
  }, [typed, controller]);
  const missing = room?.error === NOT_SET_UP;
  useEffect(() => {
    if (!missing || !setup) return;
    controller?.forget();
    void setup.refresh().then(setup.open);
  }, [missing, setup, controller]);
  if (!ctx || !controller || !room || !REACHABLE) return null;
  if (microphoneLook(room) === "starting") {
    const line = setupLine(room);
    return line && <VoiceNoticeLine line={line} />;
  }
  const notice = voiceNotice(room, inPhoneApp(window.location.pathname), elsewhere(status));
  if (!notice) return null;
  const start = () => controller.start(ctx.sessionId, null);
  const toggle = () => controller.toggleMicrophone();
  const again = async () => {
    await (isActive(room) ? toggle : start)();
    return controller.getState().trouble === "blocked";
  };
  const choose = () => {
    controller.forget();
    setup?.chooseComputer();
  };
  const press = { start, toggle, choose, allow: () => allowMicrophone(again, () => controller.denied()) };
  return (
    <VoiceNoticeLine
      line={notice.line}
      button={notice.button}
      why={notice.why}
      onPress={notice.does ? () => void press[notice.does!]() : undefined}
    />
  );
}
