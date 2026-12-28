// @vitest-environment jsdom
// The microphone in the message box shows what voice is doing (#3627).
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, describe, expect, it, vi } from "vitest";
import { composerButtons } from "@/components/assistant-ui/thread";
import { MENU_CARDS } from "@/components/shell/MenuHoverCard";
import {
  loudness, microphoneLook, setupLine, setupShare, talkLine, voiceFace, voiceNotice, type Microphone,
} from "@/voice/microphone";
import { VoiceButtons } from "@/voice/voice-buttons";
import { VoiceRoomController } from "@/voice/room-controller";
import { initialRoomState, reduceVoiceEvent, type VoiceRoomState } from "@/voice/room-state";
import { terminalMicrophone, type VoiceMode } from "@/voice-mode";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const room = (over: Partial<VoiceRoomState> = {}): VoiceRoomState => ({ ...initialRoomState, ...over });
const live = (over: Partial<VoiceRoomState> = {}) => room({ state: "listening", micAvailable: true, ...over });

const roots: Root[] = [];
afterEach(() => {
  act(() => roots.splice(0).forEach((root) => root.unmount()));
  document.body.innerHTML = "";
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function mount(first: Microphone) {
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: false, media: query, addEventListener: () => undefined, removeEventListener: () => undefined,
  }));
  const host = document.body.appendChild(document.createElement("div"));
  const root = createRoot(host);
  roots.push(root);
  const show = (microphone: Microphone) => act(() => root.render(<VoiceButtons microphone={microphone} />));
  show(first);
  const buttons = () => [...host.querySelectorAll("button")];
  return { host, show, buttons, names: () => buttons().map((button) => button.getAttribute("aria-label")) };
}

const microphone = (over: Partial<Microphone> = {}): Microphone => ({
  look: "off", share: null, talking: false, press: { does: "talk", run: () => undefined },
  turnOff: null, level: () => 0, about: "Talk instead of typing.", ...over,
});
const starting = (over: Partial<Microphone> = {}) => microphone({ look: "starting", press: null, turnOff: () => undefined, ...over });
const listening = (over: Partial<Microphone> = {}) =>
  microphone({ look: "on", press: { does: "mute", run: () => undefined }, turnOff: () => undefined, ...over });

describe("what the microphone looks like", () => {
  it.each([
    ["nobody pressed it", room(), "off"],
    ["voice starts", room({ state: "starting" }), "starting"],
    ["models download", room({ state: "downloading_models" }), "starting"],
    ["the browser asks for the microphone", room({ state: "requesting_permission" }), "starting"],
    ["the room connects", room({ state: "connecting" }), "starting"],
    ["it listens", live(), "on"],
    ["you talk", live({ state: "hearing" }), "on"],
    ["the agent thinks", live({ state: "thinking" }), "on"],
    ["the agent talks", live({ state: "speaking" }), "on"],
    ["you muted it", live({ micMuted: true }), "muted"],
    ["you muted it while the agent talks", live({ state: "speaking", micMuted: true }), "muted"],
    ["voice turns off", live({ state: "stopping" }), "off"],
    ["voice failed", room({ state: "error", error: "no" }), "off"],
  ] as const)("%s", (_, state, look) => expect(microphoneLook(state)).toBe(look));

  it("is green only once the microphone is open: the engine says listening before that", () => {
    expect(microphoneLook(room({ state: "listening", micAvailable: false }))).toBe("starting");
  });

  it("fills its ring by what is downloaded, and spins it when nobody knows how much there is", () => {
    expect(setupShare(room({ download: { model: "parakeet", bytesDone: 1, bytesTotal: 4 } }))).toBe(0.25);
    expect(setupShare(room({ download: { model: "parakeet", bytesDone: 1, bytesTotal: 0 } }))).toBeNull();
    expect(setupShare(room({ state: "starting" }))).toBeNull();
  });
});

describe("the line while voice starts", () => {
  const minutes = "Setting up voice. The first time takes a few minutes.";
  const download = { model: "parakeet", bytesDone: 900e6, bytesTotal: 2.5e9 };
  it.each([
    ["a model downloads", { state: "downloading_models", download }, "Setting up voice: 900 MB of 2.5 GB."],
    ["voice support installs", { detail: "Installing voice support (first time only, a few minutes)" }, minutes],
    ["everything downloads", { detail: "Downloading voice, 1.2 of 5.0 GB" }, minutes],
    ["a file downloads", { detail: "vibevoice / model.safetensors" }, minutes],
    ["a file is checked", { detail: "Verifying vibevoice / model.safetensors" }, null],
    ["the models only load", { detail: "Preparing transcription and speech" }, null],
    ["nothing is said yet", {}, null],
  ] as const)("%s", (_, state, line) => expect(setupLine(room({ state: "starting", ...state }))).toBe(line));
});

describe("the buttons in the message box", () => {
  const off = microphone();
  it.each([
    ["nothing to do", true, false, off, ["mic"]],
    ["you type", false, false, off, ["send"]],
    ["the agent works", true, true, off, ["stop", "mic"]],
    ["you type while the agent works", false, true, off, ["stop", "send"]],
    ["voice starts", true, false, starting(), ["off", "mic"]],
    ["voice is on", true, false, listening(), ["off", "mic"]],
    ["voice is on and the agent works", true, true, listening(), ["stop", "off", "mic"]],
    ["voice is on and you type", false, false, listening(), ["send", "off", "mic"]],
    ["voice is on, you type and the agent works", false, true, listening(), ["stop", "send", "off", "mic"]],
    ["the chat has no voice", true, false, null, ["send"]],
    ["the chat has no voice and the agent works", true, true, null, ["stop", "send"]],
  ] as const)("%s", (_, empty, working, mic, shown) => {
    const buttons = composerButtons(empty, working, mic);
    expect((["stop", "send", "off", "mic"] as const).filter((name) => buttons[name])).toEqual(shown);
  });
});

describe("pressing them", () => {
  it.each([
    ["off", microphone(), ["Talk"]],
    ["starting", starting(), ["Turn voice off", "Voice is starting"]],
    ["listening", listening(), ["Turn voice off", "Mute"]],
    ["muted", listening({ look: "muted", press: { does: "unmute", run: () => undefined } }), ["Turn voice off", "Unmute"]],
  ] as const)("%s: every button says what a press does, the microphone last", (_, state, names) => {
    expect(mount(state).names()).toEqual(names);
  });

  it("shows icons only", () => {
    const { host, show } = mount(listening());
    const visible = () => [...host.querySelectorAll("button")].map((button) => button.textContent).join("");
    expect(visible()).toBe("");
    show(starting());
    expect(visible()).toBe("");
  });

  it("runs the microphone's press and the X", () => {
    const mute = vi.fn();
    const turnOff = vi.fn();
    const { buttons } = mount(listening({ press: { does: "mute", run: mute }, turnOff }));
    act(() => buttons()[1].click());
    expect(mute).toHaveBeenCalledOnce();
    expect(turnOff).not.toHaveBeenCalled();
    act(() => buttons()[0].click());
    expect(turnOff).toHaveBeenCalledOnce();
  });

  it("does nothing while voice starts, and keeps the focus", () => {
    const { buttons, show } = mount(microphone());
    const mic = buttons()[0];
    mic.focus();
    show(starting());
    expect(document.activeElement).toBe(mic);
    expect(mic.getAttribute("aria-disabled")).toBe("true");
    expect(() => act(() => mic.click())).not.toThrow();
  });

  it("stays the same button from off to listening to muted", () => {
    const { buttons, show } = mount(microphone());
    const mic = buttons()[0];
    for (const next of [starting(), listening(), listening({ look: "muted" }), microphone()]) {
      show(next);
      expect(buttons().at(-1)).toBe(mic);
    }
  });

  it("hands the keyboard back to the microphone when the X goes away", () => {
    const { buttons } = mount(listening());
    buttons()[0].focus();
    act(() => buttons()[0].click()); // a key press clicks without a pointer
    expect(document.activeElement).toBe(buttons()[1]);
  });
});

describe("for people who do not see it", () => {
  it("is quiet until voice was used, then says every change", () => {
    const { host, show } = mount(microphone());
    const said = () => host.querySelector('[role="status"]')?.textContent;
    expect(said()).toBe("");
    show(starting());
    expect(said()).toBe("Voice is starting.");
    show(listening());
    expect(said()).toBe("Kollab hears you.");
    show(listening({ talking: true }));
    expect(said()).toBe("Kollab hears you.");
    show(listening({ look: "muted" }));
    expect(said()).toBe("The microphone is muted.");
    show(microphone());
    expect(said()).toBe("Voice is off.");
  });
});

describe("the ring and the glow", () => {
  const ring = (host: HTMLElement) => host.querySelectorAll("circle")[1];
  it("spins while it starts and fills while it downloads", () => {
    const { host, show } = mount(starting());
    expect(host.querySelector("svg[data-spins]")).not.toBeNull();
    show(starting({ share: 0.5 }));
    expect(host.querySelector("svg[data-spins]")).toBeNull();
    const [filled, whole] = [Number.parseFloat(ring(host).getAttribute("stroke-dasharray")!), 2 * Math.PI * 18];
    expect(filled / whole).toBeCloseTo(0.5, 2);
  });

  it("breathes while it listens and follows your voice while you talk", () => {
    let draw: FrameRequestCallback = () => undefined;
    vi.stubGlobal("requestAnimationFrame", (next: FrameRequestCallback) => ((draw = next), 1));
    vi.stubGlobal("cancelAnimationFrame", () => undefined);
    let level = 0.2;
    const { host, show } = mount(listening({ level: () => level }));
    const glow = () => host.querySelector<HTMLElement>(".voice-glow")!;
    expect(glow().dataset.talking).toBeUndefined();
    show(listening({ talking: true, level: () => level }));
    expect(glow().dataset.talking).toBe("true");
    expect(glow().style.getPropertyValue("--voice-level")).toBe("0.2");
    level = 0.9;
    act(() => draw(0));
    expect(glow().style.getPropertyValue("--voice-level")).toBe("0.9");
  });

  it("measures how loud a stretch of sound is, from silence to somebody close by", () => {
    const tone = (height: number) => Float32Array.from({ length: 1024 }, (_, i) => height * Math.sin(i / 5));
    expect(loudness(new Float32Array(1024))).toBe(0);
    expect(loudness(new Float32Array(0))).toBe(0);
    expect(loudness(tone(0.001))).toBe(0);
    expect(loudness(tone(0.05))).toBeGreaterThan(0.3);
    expect(loudness(tone(0.2))).toBeGreaterThan(loudness(tone(0.05)));
    expect(loudness(tone(1))).toBe(1);
  });
});

const event = (name: string, payload: Record<string, unknown>) => ({
  schema_version: 1, event_id: "1", event: name, voice_session_id: "v1", turn_id: null,
  generation: 1, sequence: 1, occurred_at_utc_ms: 0, payload,
}) as never;

const engine = {
  create: async () => ({ voice_session_id: "v1", generation: 1, state: "ready", detail: null, retryable: false }),
  join: async () => ({ livekit_url: "ws://x", participant_token: "t" }),
  stop: async () => ({}),
  events: () => new Promise<void>(() => undefined),
};
const roomThat = (setMicrophoneEnabled: (on: boolean) => Promise<unknown>) => async () => ({
  connect: async () => undefined, setMicrophoneEnabled, disconnect: () => undefined,
  onLocalSpeaking: () => undefined, onDisconnected: () => undefined, level: () => 0.4,
});

describe("one line and one button when something is wrong", () => {
  const failed = (error: string, over: Partial<VoiceRoomState> = {}) => voiceNotice(room({ state: "error", error, ...over }));
  it.each([
    ["the worker died", "Voice worker exited before joining.", "Voice stopped.", "Start Again"],
    ["another chat took voice", "Voice is active in another chat", "Voice is on in another chat.", "Use It Here"],
    ["the setup failed", "Voice setup failed: Not enough space. Voice needs 6.4 GB.", "Not enough space. Voice needs 6.4 GB.", "Try Again"],
    ["no speech model is picked", "Voice needs a speech model on this computer.", "Voice needs a speech model.", "Install (2.5 GB)"],
    ["the computer cannot run voice", "Voice needs an Apple silicon Mac to hear you.", "Voice cannot run on this computer.", null],
    ["the engine says the same in other words", "Voice mode requires an Apple Silicon macOS host.", "Voice cannot run on this computer.", null],
  ] as const)("%s", (_, error, line, button) => {
    expect(failed(error)).toMatchObject({ line, button });
  });

  it("says when the memory ran out", () => {
    expect(voiceNotice(room({ state: "resource_shortage", error: "MemoryError: VibeVoice" })))
      .toMatchObject({ line: "This computer ran out of memory.", button: "Start Again", why: "MemoryError: VibeVoice" });
  });

  it("keeps the engine's own words for whoever looks for them", () => {
    expect(failed("Voice worker exited before joining.")?.why).toBe("Voice worker exited before joining.");
  });

  it("is quiet while all is well, and while voice turns off", () => {
    expect(voiceNotice(room())).toBeNull();
    expect(voiceNotice(live())).toBeNull();
    expect(voiceNotice(room({ state: "stopped" }))).toBeNull();
  });

  it("says where to allow the microphone, on a computer and on a phone", () => {
    const denied = { ...initialRoomState, trouble: "denied" as const };
    expect(voiceNotice(denied)?.line).toBe("Press the icon next to the address, then switch the microphone on.");
    expect(voiceNotice(denied, true)?.line).toBe("Turn the microphone on for Kollab in your phone's settings.");
  });

  it("names the reason and not the end when another chat takes voice", () => {
    let state = reduceVoiceEvent(live(), event("voice.error", { message: "Voice is active in another chat", retryable: false }));
    state = reduceVoiceEvent(state, event("voice.state", { state: "error", detail: "The voice worker stopped.", retryable: true }));
    expect(voiceNotice(state)).toMatchObject({ line: "Voice is on in another chat.", button: "Use It Here", does: "start" });
  });

  it("is off at once when another chat takes voice, before the old room has closed", () => {
    const taken = { code: "not_owner", message: "Voice is active in another chat", retryable: false };
    const state = reduceVoiceEvent(live(), event("voice.error", taken));
    expect(microphoneLook(state)).toBe("off");
    expect(voiceNotice(state)).toMatchObject({ line: "Voice is on in another chat.", button: "Use It Here" });
  });

  it("shows a hiccup while voice stays on, and drops it when the talk goes on", () => {
    const hurt = reduceVoiceEvent(live(), event("voice.error", { message: "The assistant went quiet.", retryable: true }));
    expect(voiceNotice(hurt)).toMatchObject({ line: "The assistant went quiet.", button: null });
    expect(voiceNotice(reduceVoiceEvent(hurt, event("voice.state", { state: "listening" })))).not.toBeNull();
    expect(voiceNotice(reduceVoiceEvent(hurt, event("voice.state", { state: "hearing" })))).toBeNull();
  });

  it.each([
    ["NotAllowedError", "The microphone is blocked.", "Allow Microphone"],
    ["NotFoundError", "No microphone found.", "Try Again"],
  ])("knows a microphone it may not or cannot use: %s", async (name, line, button) => {
    const refused = async () => { throw new DOMException("no", name); };
    const controller = new VoiceRoomController(engine as never, roomThat(refused));
    await controller.start("s1", null);
    expect(voiceNotice(controller.getState())).toMatchObject({ line, button });
    expect(microphoneLook(controller.getState())).toBe("off");
  });

  it("offers the microphone again when an unmute is refused, and stays muted", async () => {
    let allowed = true;
    const controller = new VoiceRoomController(engine as never, roomThat(async (on) => {
      if (on && !allowed) throw new DOMException("no", "NotAllowedError");
    }));
    await controller.start("s1", null);
    expect(controller.level()).toBe(0.4);
    await controller.toggleMicrophone();
    expect(controller.level()).toBe(0);
    allowed = false;
    await controller.toggleMicrophone();
    expect(microphoneLook(controller.getState())).toBe("muted");
    expect(voiceNotice(controller.getState())).toMatchObject({ line: "The microphone is blocked.", does: "allow" });
    allowed = true;
    await controller.toggleMicrophone();
    expect(microphoneLook(controller.getState())).toBe("on");
    expect(voiceNotice(controller.getState())).toBeNull();
  });

  it("goes away when you go on typing", async () => {
    const controller = new VoiceRoomController(engine as never, roomThat(async () => { throw new Error("gone"); }));
    await controller.start("s1", null);
    expect(voiceNotice(controller.getState())).not.toBeNull();
    controller.forget();
    expect(voiceNotice(controller.getState())).toBeNull();
  });
});

describe("a press while the last talk still closes", () => {
  /** Like the real engine: until a talk is gone, asking for a new one hands out the old one. */
  const slowEngine = () => {
    let talk: string | null = null;
    let made = 0;
    let gone: () => void = () => undefined;
    let say: (e: never) => void = () => undefined;
    const api = {
      ...engine,
      create: async () => ({ ...(await engine.create()), voice_session_id: (talk ??= `v${++made}`) }),
      stop: () => new Promise<void>((done) => { gone = () => { talk = null; done(); }; }),
      events: (_id: string, _cursor: string | null, _signal: AbortSignal, on: (e: never) => void) => {
        say = on;
        return engine.events();
      },
    };
    const controller = new VoiceRoomController(api as never, roomThat(async () => undefined));
    return { controller, made: () => made, gone: () => gone(), say: (e: never) => say(e), look: () => microphoneLook(controller.getState()) };
  };
  const everythingRan = () => new Promise((done) => setTimeout(done));

  it("starts the next talk as soon as the last one is gone", async () => {
    const { controller, made, gone, look } = slowEngine();
    await controller.start("s1", null);
    const off = controller.stop();
    expect(look()).toBe("off");
    const again = controller.start("s1", null);
    expect(look()).toBe("starting");
    await everythingRan();
    expect(made()).toBe(1);
    gone();
    await Promise.all([off, again]);
    expect(made()).toBe(2);
    expect(look()).toBe("on");
  });

  it("takes voice back from another chat right away", async () => {
    const { controller, made, gone, say, look } = slowEngine();
    await controller.start("s1", null);
    say(event("voice.error", { code: "not_owner", message: "Voice is active in another chat" }));
    const back = controller.start("s1", null);
    await everythingRan();
    gone();
    await back;
    expect(made()).toBe(2);
    expect(look()).toBe("on");
    expect(voiceNotice(controller.getState())).toBeNull();
  });

  it("the X also ends a start that still waits", async () => {
    const { controller, made, gone, look } = slowEngine();
    await controller.start("s1", null);
    const presses = [controller.stop(), controller.start("s1", null), controller.stop()];
    expect(look()).toBe("off");
    await everythingRan();
    gone();
    await Promise.all(presses);
    expect(made()).toBe(1);
    expect(controller.getState().state).toBe("stopped");
  });
});

describe("the agent's face", () => {
  it.each([
    [live(), null], [live({ state: "hearing" }), null], [live({ state: "thinking" }), "thinking"],
    [live({ state: "speaking" }), "speaking"], [room({ state: "stopped" }), null],
  ] as const)("%#", (state, face) => expect(voiceFace(state)).toBe(face));
});

describe("the hover cards", () => {
  it("name what a press does", () => {
    expect([MENU_CARDS.voiceTalk, MENU_CARDS.voiceMute, MENU_CARDS.voiceUnmute, MENU_CARDS.voiceOff].map((card) => card.title))
      .toEqual(["Talk", "Mute", "Unmute", "Turn Voice Off"]);
  });

  it("say where your voice and your words go", () => {
    const view = (over: object) => ({ remote_llm: true, remote_llm_host: "chatgpt.com", ...over }) as never;
    expect(talkLine(null, false)).toBe("Talk instead of typing. The first time, Kollab sets voice up for you.");
    expect(talkLine(view({}), false)).toBe("Talk instead of typing. Your voice stays on this computer. Only the words go to chatgpt.com.");
    expect(talkLine(view({ remote_llm: false }), false)).toBe("Talk instead of typing. Your voice and your words stay on this computer.");
    expect(talkLine(view({}), true)).toBe("Talk instead of typing. Your voice goes to your own computer and stays there. Only the words go to chatgpt.com.");
  });
});

describe("a page that cannot reach the voice room", () => {
  const voice = (over: Partial<VoiceMode> = {}): VoiceMode => ({ pending: false, error: null, on: false, toggle: () => undefined, activity: null, ...over });
  it("uses the same microphone as a switch for /voice", () => {
    expect(terminalMicrophone(voice(), false)).toMatchObject({ look: "off", press: { does: "talk" }, turnOff: null });
    expect(terminalMicrophone(voice({ pending: true }), true)).toMatchObject({ look: "starting", press: null });
    expect(terminalMicrophone(voice({ on: true }), false)).toMatchObject({ look: "on", press: { does: "off" }, turnOff: null });
  });

  it("waits for the running turn, because /voice is a turn too", () => {
    expect(terminalMicrophone(voice(), true).press).toBeNull();
  });

  it("glows with what that computer hears", () => {
    const hears = terminalMicrophone(voice({ on: true, activity: { stage: "hearing", level: 0.7 } }), false);
    expect(hears.talking).toBe(true);
    expect(hears.level()).toBe(0.7);
  });
});
