// @vitest-environment jsdom
// Each device talks with its own microphone (#3638): the one it uses itself, or the one that was picked on it.
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import VoiceSettingsPage from "@/components/panels/VoiceSettingsPage";
import {
  listMicrophones, microphoneWish, missingMicrophone, onMicrophonePick, pickedMicrophone, pickMicrophone,
} from "@/voice/device-microphone";
import { createLiveKitRoom } from "@/voice/livekit-room";
import { voiceNotice } from "@/voice/microphone";
import { createPhoneAudio, type PhoneCallTransport } from "@/voice/phone-audio";
import { VoiceRoomController } from "@/voice/room-controller";
import { initialRoomState } from "@/voice/room-state";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const mic = (deviceId: string, label: string, groupId: string) => ({ kind: "audioinput", deviceId, label, groupId });
const MAC = mic("mac", "MacBook Pro Microphone (Built-in)", "a");
const PODS = mic("pods", "AirPods Pro (Bluetooth)", "b");
/** Chrome on a Mac: what the Mac uses comes first, once more. */
const chrome = (own: ReturnType<typeof mic>, ...others: ReturnType<typeof mic>[]) => [
  mic("default", `Default - ${own.label}`, own.groupId), own, ...others,
];

/** This device's microphones. Without a name, the person has not allowed one yet. */
class Devices extends EventTarget {
  opened: (string | null)[] = [];
  constructor(public all: ReturnType<typeof mic>[]) { super(); }
  enumerateDevices = async () => [...this.all, { kind: "videoinput", deviceId: "camera", label: "Camera", groupId: "a" }];
  getUserMedia = async ({ audio }: { audio: MediaTrackConstraints }) => {
    this.opened.push((audio.deviceId as { ideal: string } | undefined)?.ideal ?? null);
    return { getTracks: () => [] } as unknown as MediaStream;
  };
  become(all: ReturnType<typeof mic>[]) {
    this.all = all;
    this.dispatchEvent(new Event("devicechange"));
  }
}
const has = (...all: ReturnType<typeof mic>[]) => {
  const devices = new Devices(all);
  Object.defineProperty(navigator, "mediaDevices", { configurable: true, value: devices });
  return devices;
};

beforeEach(() => pickMicrophone(null));
afterEach(() => {
  pickMicrophone(null);
  Reflect.deleteProperty(navigator, "mediaDevices");
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("the microphones of a device", () => {
  it.each([
    ["Chrome names the Mac's own choice twice", chrome(PODS, MAC), "AirPods Pro", ["AirPods Pro", "MacBook Pro Microphone"]],
    ["Safari and Firefox name each one once, the own one first", [MAC, PODS], "MacBook Pro Microphone", ["MacBook Pro Microphone", "AirPods Pro"]],
    ["a name ends with its number", [mic("s", "Studio Mic (046d:0825)", "s")], "Studio Mic", ["Studio Mic"]],
    ["brackets that belong to the name stay", [mic("s", "Desk (Left)", "s")], "Desk (Left)", ["Desk (Left)"]],
  ])("%s", async (_, all, own, names) => {
    has(...all);
    const list = await listMicrophones();
    expect(list?.own).toBe(own);
    expect(list?.all.map(({ label }) => label)).toEqual(names);
  });

  it("are not known before the person allowed one", async () => {
    has(mic("", "", ""));
    expect(await listMicrophones()).toBeNull();
    pickMicrophone({ id: "pods", label: "AirPods Pro" });
    expect(await missingMicrophone()).toBeNull(); // nobody can say that yet
  });
});

describe("the picked microphone", () => {
  it("stays on this device until the person goes back to the device's own", async () => {
    const heard = vi.fn();
    const leave = onMicrophonePick(heard);
    expect(microphoneWish()).not.toHaveProperty("deviceId");
    pickMicrophone({ id: "pods", label: "AirPods Pro" });
    expect(microphoneWish().deviceId).toEqual({ ideal: "pods" });
    vi.resetModules();
    const reloaded = await import("@/voice/device-microphone");
    expect(reloaded.pickedMicrophone()).toEqual({ id: "pods", label: "AirPods Pro" });
    pickMicrophone(null);
    expect(window.localStorage.length).toBe(0);
    leave();
    pickMicrophone({ id: "mac", label: "MacBook Pro Microphone" });
    expect(heard).toHaveBeenCalledTimes(2);
  });

  it.each(["{", '"pods"', '{"id":4}', "null"])("is the device's own when %s was kept", async (kept) => {
    window.localStorage.setItem("kollab:voice-microphone", kept);
    vi.resetModules();
    expect((await import("@/voice/device-microphone")).pickedMicrophone()).toBeNull();
  });

  it("is found again by its name when the browser gave it another number", async () => {
    pickMicrophone({ id: "old", label: "AirPods Pro" });
    has(...chrome(MAC, PODS));
    expect(await missingMicrophone()).toBeNull();
    expect(pickedMicrophone()).toEqual({ id: "pods", label: "AirPods Pro" });
  });

  it("is missing while it is not connected", async () => {
    pickMicrophone({ id: "pods", label: "AirPods Pro" });
    has(...chrome(MAC));
    expect(await missingMicrophone()).toEqual({ wanted: "AirPods Pro", used: "MacBook Pro Microphone" });
    expect(pickedMicrophone()?.id).toBe("pods"); // it is used again when it is back
  });
});

describe("a talk", () => {
  const view = {
    voice_session_id: "v", control_session_id: "s", conversation_session_id: "s", agent_id: "a", thread_id: null, voice_provider_profile_id: "p",
    voice_prompt_revision: "r", state: "listening", generation: 1, detail: null, retryable: false,
  };
  const api = {
    create: async () => view, stop: async () => undefined, events: () => new Promise<void>(() => undefined),
    join: async () => ({ livekit_url: "ws://127.0.0.1:1", participant_token: "t" }),
  };
  const talk = async () => {
    const room = { connect: async () => undefined, setMicrophoneEnabled: async () => undefined, disconnect: () => undefined, onLocalSpeaking: () => undefined, onDisconnected: () => undefined };
    const controller = new VoiceRoomController(api as never, async () => room as never);
    await controller.start("s", null);
    await vi.waitFor(() => expect(controller.getState().micAvailable).toBe(true));
    await new Promise((next) => setTimeout(next, 0));
    return controller;
  };

  it("says when the picked microphone is not the one that hears", async () => {
    pickMicrophone({ id: "pods", label: "AirPods Pro" });
    has(...chrome(MAC));
    const controller = await talk();
    expect(voiceNotice(controller.getState())).toEqual({
      line: "AirPods Pro is not connected. Kollab hears you with MacBook Pro Microphone.", button: null, does: null,
    });
    controller.forget(); // the person typed on
    expect(voiceNotice(controller.getState())).toBeNull();
  });

  it("says nothing about it otherwise", async () => {
    has(...chrome(MAC, PODS));
    expect(voiceNotice((await talk()).getState())).toBeNull();
    pickMicrophone({ id: "pods", label: "AirPods Pro" });
    expect(voiceNotice((await talk()).getState())).toBeNull();
  });

  it("is about something else once the person is heard, or once voice is off", () => {
    const instead = { wanted: "AirPods Pro", used: "MacBook Pro Microphone" };
    const line = { id: "1", role: "user", text: "Hi.", final: true } as never;
    expect(voiceNotice({ ...initialRoomState, state: "listening", instead, lines: [line] })).toBeNull();
    expect(voiceNotice({ ...initialRoomState, state: "idle", instead })).toBeNull();
  });
});

const livekit = vi.hoisted(() => ({ options: [] as unknown[], switched: [] as unknown[][], refuse: false, heard: 0 }));
vi.mock("livekit-client", () => ({
  Room: class {
    localParticipant = { setMicrophoneEnabled: async () => undefined, getTrackPublication: () => ({ audioTrack: {} }) };
    constructor(options: unknown) { livekit.options.push(options); }
    on() { return this; }
    disconnect() {}
    async switchActiveDevice(...asked: unknown[]) {
      livekit.switched.push(asked);
      if (livekit.refuse) throw new Error("no");
    }
  },
  RoomEvent: {}, Track: { Source: {}, Kind: {} },
  createAudioAnalyser: () => { livekit.heard += 1; return { analyser: {}, cleanup: async () => undefined }; },
}));

it("a room on this computer opens the picked microphone and follows another pick", async () => {
  const plain = await createLiveKitRoom();
  expect(livekit.options.at(-1)).not.toHaveProperty("audioCaptureDefaults");
  await plain.disconnect();
  pickMicrophone({ id: "pods", label: "AirPods Pro" });
  expect(livekit.switched).toEqual([]); // that talk is over
  const room = await createLiveKitRoom();
  expect(livekit.options.at(-1)).toMatchObject({ audioCaptureDefaults: { deviceId: { ideal: "pods" } } });
  await room.setMicrophoneEnabled(true);
  const heard = livekit.heard;
  pickMicrophone({ id: "mac", label: "MacBook Pro Microphone" });
  await vi.waitFor(() => expect(livekit.heard).toBe(heard + 1)); // the glow follows the new one
  pickMicrophone(null);
  livekit.refuse = true;
  pickMicrophone({ id: "pods", label: "AirPods Pro" }); // it will not open: nothing breaks
  livekit.refuse = false;
  expect(livekit.switched).toEqual([["audioinput", "mac", false], ["audioinput", "default", false], ["audioinput", "pods", false]]);
});

describe("a talk on the phone", () => {
  async function call() {
    const opened: (string | null)[] = [];
    const ended: number[] = [];
    const asks: { refuse: boolean; held: (() => void)[] | null } = { refuse: false, held: null };
    const transport: PhoneCallTransport = {
      callOpen: async ({ id }) => ({ ok: true, id, input_rate: 16_000, output_rate: 24_000, frame_ms: 200 }),
      callTick: async ({ id, n }) => ({ ok: true, id, n, audio: "" }),
      callClose: async () => ({ ok: true }),
    };
    const audio = createPhoneAudio({
      transport, workletUrl: "stub://worklet",
      audioContextFactory: () => ({
        sampleRate: 16_000, state: "running", destination: {}, resume: async () => undefined, close: async () => undefined,
        audioWorklet: { addModule: async () => undefined }, createMediaStreamSource: () => ({ connect() {}, disconnect() {} }),
      }) as unknown as AudioContext,
      workletNodeFactory: () => ({ port: { onmessage: null, postMessage() {} }, connect() {}, disconnect() {} }) as unknown as AudioWorkletNode,
      getUserMedia: async ({ audio }) => {
        if (asks.refuse) throw new Error("no");
        const at = opened.push((audio as MediaTrackConstraints & { deviceId?: { ideal: string } }).deviceId?.ideal ?? null) - 1;
        if (asks.held) await new Promise<void>((go) => asks.held!.push(go));
        return { getTracks: () => [{ stop: () => ended.push(at) }] } as unknown as MediaStream;
      },
    });
    await audio.start("v", 1);
    return { audio, opened, ended, asks };
  }

  it("opens another pick in place of the one that is open", async () => {
    pickMicrophone({ id: "pods", label: "AirPods Pro" });
    const { audio, opened, ended } = await call();
    pickMicrophone(null);
    await vi.waitFor(() => expect(ended).toEqual([0]));
    expect(opened).toEqual(["pods", null]);
    await audio.stop();
    expect(ended).toEqual([0, 1]);
    pickMicrophone({ id: "pods", label: "AirPods Pro" });
    await new Promise((next) => setTimeout(next, 0));
    expect(opened).toHaveLength(2); // the talk is over
  });

  it("keeps the open one when the new one will not open, and only the last of two quick picks stays open", async () => {
    const { audio, opened, ended, asks } = await call();
    asks.refuse = true;
    pickMicrophone({ id: "pods", label: "AirPods Pro" });
    await new Promise((next) => setTimeout(next, 0));
    expect([opened, ended]).toEqual([[null], []]);
    asks.refuse = false;
    asks.held = [];
    pickMicrophone({ id: "one", label: "One" });
    pickMicrophone({ id: "two", label: "Two" });
    expect(opened).toEqual([null, "one", "two"]);
    asks.held[1](); // the later one opens first
    await vi.waitFor(() => expect(ended).toEqual([0]));
    asks.held[0]();
    await vi.waitFor(() => expect(ended).toEqual([0, 1]));
    pickMicrophone(null);
    await audio.stop();
    asks.held[2](); // the talk ended before this one opened
    await vi.waitFor(() => expect(ended).toEqual([0, 1, 2, 3]));
  });

  it("opens nothing while the person is muted, and the new pick after", async () => {
    const { audio, opened } = await call();
    await audio.setMuted(true);
    pickMicrophone({ id: "pods", label: "AirPods Pro" });
    await new Promise((next) => setTimeout(next, 0));
    expect(opened).toEqual([null]);
    await audio.setMuted(false);
    expect(opened).toEqual([null, "pods"]);
    await audio.stop();
  });
});

describe("the page", () => {
  const roots: Root[] = [];
  const contexts: { state: string }[] = [];
  beforeEach(() => {
    vi.useFakeTimers();
    vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
    vi.stubGlobal("AudioContext", class {
      state = "running";
      constructor() { contexts.push(this); }
      resume = async () => undefined;
      close = async () => { this.state = "closed"; };
      createMediaStreamSource = () => ({ connect() {} });
      createAnalyser = () => ({ fftSize: 0, getFloatTimeDomainData: () => undefined });
    });
    vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => undefined);
  });
  afterEach(() => {
    act(() => roots.splice(0).forEach((root) => root.unmount()));
    document.body.innerHTML = "";
    contexts.length = 0;
    window.history.replaceState(null, "", "/");
  });
  const after = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));
  const row = () => document.querySelector("section[aria-label=Microphone]");
  const press = async (name: string) => {
    act(() => [...row()!.querySelectorAll("button")].find((one) => (one.getAttribute("aria-label") ?? one.textContent)?.startsWith(name))!.click());
    await after(0);
  };
  const model = { state: "ready", problem: null, downloaded: 1, total: 1, use: false };
  async function open() {
    const settings = {
      computer: "devbox", own_voice: null, instructions: "", personality: "casual", reasoning: "chat", voiceprint: false,
      preferences: { stt_engine: "parakeet", tts_engine: "vibevoice", vibevoice_voice: "Carter", speaker_gate: false, speaker_threshold: 0.35, context_lines: 10 },
      voices: { vibevoice: ["Carter"], kokoro: [] }, answers: { with: null, job: "voice", remote: false, host: null },
      models: { parakeet: model, whisper: model, vibevoice: model, kokoro: model, match: model },
    };
    const root = createRoot(document.body.appendChild(document.createElement("div")));
    roots.push(root);
    await act(async () => root.render(
      <VoiceSettingsPage api={{ json: async () => settings } as unknown as EngineApi} runsOn={false} onNetwork={() => undefined} onProviders={null} />,
    ));
    await after(0);
  }

  it("has no microphone where the browser gives none", async () => {
    await open();
    expect(row()).toBeNull();
  });

  it("follows what is plugged in, and keeps the pick for when it is back", async () => {
    const devices = has(...chrome(MAC, PODS));
    vi.spyOn(navigator, "platform", "get").mockReturnValue("MacIntel");
    await open();
    expect(row()!.textContent).toContain("MacBook Pro Microphonethe one your Mac uses");
    await press("More for Microphone");
    await press("AirPods Pro");
    expect(row()!.textContent).toContain("AirPods Proonly on this computer");
    devices.become(chrome(MAC));
    await after(0);
    expect(row()!.textContent).toContain("MacBook Pro MicrophoneAirPods Pro is not connected");
    devices.become(chrome(MAC, PODS));
    await after(0);
    expect(row()!.textContent).toContain("AirPods Proonly on this computer");
  });

  it("does not call every computer a Mac", async () => {
    has(...chrome(MAC, PODS));
    vi.spyOn(navigator, "platform", "get").mockReturnValue("Linux x86_64");
    await open();
    expect(row()!.textContent).toContain("the one your computer uses");
    await press("More for Microphone");
    expect(row()!.textContent).toContain("Same as This Computer");
  });

  it("speaks of the phone on a phone", async () => {
    window.history.replaceState(null, "", "/relay/v1/phone/");
    has(mic("", "", ""));
    await open();
    expect(row()!.textContent).toContain("The one your phone uses");
    await press("More for Microphone");
    expect(row()!.textContent).toContain("Same as This Phone");
    expect(row()!.textContent).toContain("This is for this phone only. Your computers use their own microphones.");
  });

  it("tests the picked microphone for ten seconds, and starts over with another pick", async () => {
    const devices = has(...chrome(MAC, PODS));
    await open();
    await press("More for Microphone");
    await press("Test");
    expect(row()!.textContent).toContain("Say something. The bars follow your voice.");
    await after(9000);
    await press("AirPods Pro");
    expect(devices.opened).toEqual([null, "pods"]);
    expect(contexts.map(({ state }) => state)).toEqual(["closed", "running"]);
    await after(9000);
    expect(row()!.textContent).toContain("Say something.");
    await after(1000);
    expect(row()!.textContent).not.toContain("Say something.");
    expect(contexts.map(({ state }) => state)).toEqual(["closed", "closed"]);
  });

  it("closes the microphone when Settings close in the middle of a test", async () => {
    has(...chrome(MAC));
    await open();
    await press("More for Microphone");
    await press("Test");
    act(() => roots.splice(0).forEach((root) => root.unmount()));
    await after(0);
    expect(contexts.map(({ state }) => state)).toEqual(["closed"]);
  });
});
