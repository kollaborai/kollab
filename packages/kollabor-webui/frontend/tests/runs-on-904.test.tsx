// @vitest-environment jsdom
// Settings > Voice > Runs On (#904): which of the person's computers hears and speaks, and what the pages say when none does.
// tests/acceptance/voice-runs-on-904.browser.mjs drives the whole app in a browser.
import { act, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import VoiceSettingsPage from "@/components/panels/VoiceSettingsPage";
import VoiceSetupPage from "@/components/panels/VoiceSetupPage";
import { microphoneLook, setupLine, talkLine, voiceNotice } from "@/voice/microphone";
import { initialRoomState, type VoiceRoomState } from "@/voice/room-state";
import type { VoiceSessionView } from "@/voice/types";
import { VoiceSetupContext, VoiceSetupRing } from "@/voice/setup-ring";
import { VoiceButtons } from "@/voice/voice-buttons";
import { canBePicked, kindLine, stateLine, type VoiceComputer, type VoiceComputers } from "@/voice/voice-computers";
import { useMicrophone, VoiceNotice, VoiceRoomProvider } from "@/voice/voice-room";
import { computerNote, whereLine, type VoiceSettings } from "@/voice/voice-settings";
import { AWAY_MS, goesTo, VoiceSetup, type VoiceSetupStatus } from "@/voice/voice-setup";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const GB = 1e9;
const ready = { state: "ready" as const, downloaded: 5 * GB, total: 5 * GB };
const devbox: VoiceComputer = { id: "a", name: "devbox", here: true, system: "Darwin", apple_chip: true, ...ready };
const studio: VoiceComputer = { ...devbox, id: "b", name: "studio", here: false, state: "needed", downloaded: 0 };
const server: VoiceComputer = { id: "c", name: "server-1", here: false, system: "Linux", apple_chip: false, state: "unsupported", downloaded: 0, total: 0 };
const list = (over: Partial<VoiceComputers> = {}): VoiceComputers => ({ choice: "", now: "a", automatic: "a", computers: [devbox, studio, server], ...over });
const status = (over: Partial<VoiceSetupStatus> = {}): VoiceSetupStatus => ({
  ...ready, problem: null, seconds_left: null, computer: "devbox", here: true, voice: "Carter", parts: {}, ...over,
});
const off = status({ state: "away", computer: "studio", here: false, voice: null, problem: { kind: "off", detail: "studio is off. Voice runs there." } });
const has = (total: number) => ({ state: "ready" as const, problem: null, downloaded: total, total, use: false });
const settings = (over: Partial<VoiceSettings> = {}): VoiceSettings => ({
  computer: "devbox", system: "Darwin", here: true, picked: false, away: null,
  preferences: {
    stt_engine: "parakeet", tts_engine: "vibevoice", vibevoice_voice: "Carter", vibevoice_steps: 5, vibevoice_cfg: 1.5,
    kokoro_voice: "af_heart", kokoro_speed: 1, speaker_gate: false, speaker_threshold: 0.35, context_lines: 10,
  },
  voices: { vibevoice: ["Carter", "Emma"], kokoro: ["af_heart"] },
  own_voice: null, instructions: "", personality: "casual", reasoning: "chat", voiceprint: false,
  answers: { with: null, job: "default", remote: true, host: "chatgpt.com" },
  models: { parakeet: has(2.5e9), whisper: has(148e6), vibevoice: has(2e9), kokoro: has(142e6), match: has(26e6) },
  ...over,
});

/** The engine: the computers, the setup and the settings, each as the test says. */
class Engine {
  calls: string[] = [];
  refuses: string | null = null;
  constructor(public computers: VoiceComputers, public setup = status(), public settings_ = settings()) {}
  json = vi.fn(async (path: string, init: RequestInit = {}) => {
    const { method = "GET", body } = init;
    if (method !== "GET") this.calls.push(`${method} ${path}${body ? ` ${body}` : ""}`);
    if (this.refuses && method !== "GET") throw new Error(this.refuses);
    if (path === "/voice/computers") {
      if (method === "PUT") {
        const { id } = JSON.parse(String(body));
        this.computers = { ...this.computers, choice: id, now: id || this.computers.automatic };
      }
      return this.computers;
    }
    if (path.endsWith("/start")) this.setup = { ...this.setup, state: "running", problem: null };
    return path.startsWith("/voice/setup") ? this.setup : this.settings_;
  });
}

const roots: Root[] = [];
let endWatch = () => {};
beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal("matchMedia", (query: string) => ({ matches: false, media: query, addEventListener: () => undefined, removeEventListener: () => undefined }));
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
});
afterEach(() => {
  act(() => roots.splice(0).forEach((root) => root.unmount()));
  endWatch();
  document.body.innerHTML = "";
  window.history.replaceState(null, "", "/");
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

const after = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));
const text = () => document.body.textContent ?? "";
const button = (name: string) => [...document.body.querySelectorAll<HTMLButtonElement>("button")]
  .find((one) => (one.getAttribute("aria-label") ?? one.textContent) === name);
const press = async (name: string) => {
  const found = button(name);
  if (!found) throw new Error(`no button ${name}`);
  act(() => found.click());
  await after(0);
};
/** The pick of a computer: its button begins with the name. */
const row = (name: string) => [...document.body.querySelectorAll<HTMLButtonElement>("button[aria-pressed]")]
  .find((one) => one.textContent!.startsWith(name))!;
const pick = async (name: string) => {
  act(() => row(name).click());
  await after(0);
};

async function show(engine: Engine, screen: (api: EngineApi) => ReactNode) {
  const opened = { settings: false };
  const turn = (next: boolean) => { opened.settings = next; setup.settings(next); };
  const setup: VoiceSetup = new VoiceSetup(engine as unknown as EngineApi, { open: () => turn(true), close: () => turn(false) });
  const root = createRoot(document.body.appendChild(document.createElement("div")));
  roots.push(root);
  endWatch = setup.watch();
  await act(async () => root.render(<VoiceSetupContext.Provider value={setup}>{screen(engine as unknown as EngineApi)}</VoiceSetupContext.Provider>));
  await after(0);
  engine.calls.length = 0;
  return { setup, opened, turn: (next: boolean) => act(async () => turn(next)) };
}
const onNetwork = vi.fn();
const runsOn = (engine: Engine) => show(engine, (api) => <VoiceSettingsPage api={api} runsOn onNetwork={onNetwork} onProviders={null} />);

describe("the list", () => {
  it("shows Automatic, each computer, what it is and how voice is on it", async () => {
    await runsOn(new Engine(list()));
    expect(row("Automatic").textContent).toBe("AutomaticTakes the best one that is on. Right now that is devbox");
    expect(row("Automatic").getAttribute("aria-pressed")).toBe("true");
    expect(row("devbox").textContent).toBe("devboxThis Mac, Apple chipReady");
    expect(row("studio").textContent).toBe("studioMac with an Apple chip5 GB to download");
    expect(row("server-1").textContent).toBe("server-1Linux, no Apple chipCannot run voice");
    expect(row("server-1").disabled).toBe(true);
    expect(text()).toContain("Models on devbox");
    expect(text()).toContain("Your voice stays on this computer.");
    expect(button("Open Network")).toBeUndefined();
  });

  it.each([
    ["off", "Off"], ["closed", "Closed to other computers"], ["old", "Needs a newer Kollab"], ["running", "Downloading"],
    ["error", "5 GB to download"], ["paused", "5 GB to download"],
  ] as const)("says that a computer is %s", (state, line) => {
    expect(stateLine({ ...studio, state })).toBe(line);
    expect(canBePicked({ ...studio, state })).toBe(!["off", "closed", "old"].includes(state));
  });

  it.each([
    [devbox, false, "This Mac, Apple chip"], [devbox, true, "Mac with an Apple chip"],
    [{ ...devbox, apple_chip: false }, false, "This Mac, no Apple chip"], [{ ...studio, apple_chip: false }, false, "Mac without an Apple chip"],
    [{ ...server, here: true }, false, "This computer, Linux, no Apple chip"], [{ ...server, here: true }, true, "Linux, no Apple chip"],
    [{ ...server, system: "Windows" }, false, "Windows, no Apple chip"], [{ ...server, system: undefined }, false, ""],
  ] as [VoiceComputer, boolean, string][])("says what kind of computer it is: %#", (computer, phone, line) => {
    expect(kindLine(computer, phone)).toBe(line);
  });

  it("sees a computer that is switched on meanwhile", async () => {
    const engine = new Engine(list({ computers: [devbox, { ...studio, state: "off" }] }));
    await runsOn(engine);
    expect(row("studio").textContent).toContain("Off");
    engine.computers = list({ computers: [devbox, { ...studio, ...ready }] });
    await after(5000);
    expect(row("studio").textContent).toContain("Ready");
  });

  it("shows the way to Network when no computer can run voice", async () => {
    const engine = new Engine(list({ now: "", automatic: "", computers: [{ ...server, here: true }] }), status({ state: "unsupported" }));
    await runsOn(engine);
    expect(row("Automatic").textContent).toBe("AutomaticTakes the best one that is on.");
    expect(text()).not.toContain("Models on");
    await press("Open Network");
    expect(onNetwork).toHaveBeenCalled();
  });
});

describe("a pick", () => {
  it("is shown at once, and everything about voice is asked again", async () => {
    const engine = new Engine(list({ computers: [devbox, { ...studio, ...ready }] }));
    await runsOn(engine);
    engine.settings_ = settings({ computer: "studio", here: false, picked: true });
    engine.setup = status({ computer: "studio", here: false });
    await pick("studio");
    expect(engine.calls).toEqual(['PUT /voice/computers {"id":"b"}']);
    expect(row("studio").getAttribute("aria-pressed")).toBe("true");
    expect(row("Automatic").getAttribute("aria-pressed")).toBe("false");
    expect(text()).toContain("Models on studio");
    expect(text()).toContain("Your voice goes to studio, your own computer, and stays there.");
    await pick("Automatic");
    expect(engine.calls.at(-1)).toBe('PUT /voice/computers {"id":""}');
  });

  it("does not get the setup of the last one for a moment", async () => {
    await runsOn(new Engine(list({ computers: [devbox, { ...studio, ...ready }] }), status({ state: "paused", downloaded: GB })));
    expect(button("Resume")).toBeTruthy();
    await pick("studio");
    expect(button("Resume")).toBeUndefined();
    expect(row("studio").textContent).toContain("Ready");
  });

  it("offers the download that it needs, and shows how far that is", async () => {
    const engine = new Engine(list());
    const { setup } = await runsOn(engine);
    expect(button("Download, 5 GB")).toBeUndefined(); // no download that nobody asked for
    engine.setup = status({ state: "needed", downloaded: 0, total: 5.1 * GB, computer: "studio", here: false });
    await pick("studio");
    expect(text()).not.toContain("Models on"); // they come with the download
    await press("Download, 5 GB");
    expect(engine.calls).toEqual(['PUT /voice/computers {"id":"b"}', "POST /voice/setup/start"]);
    engine.setup = { ...engine.setup, downloaded: 2.55 * GB };
    await act(() => setup.refresh());
    expect(document.querySelector("[data-computer=studio] [role=progressbar]")?.getAttribute("aria-valuenow")).toBe("50");
    engine.setup = { ...engine.setup, state: "error", problem: { kind: "internet", detail: "" } };
    await act(() => setup.refresh());
    expect(document.querySelector("[data-computer=studio] [role=status]")?.textContent).toBe("Internet Dropped. 2.5 of 5.1 GB is kept");
    expect(button("Try Again")).toBeTruthy();
  });

  it("that is refused goes back, and says why", async () => {
    const engine = new Engine(list({ computers: [devbox, { ...studio, ...ready }] }));
    await runsOn(engine);
    engine.refuses = "attic keeps the settings of all your computers, and did not take this one. Try again when it is on.";
    await pick("studio");
    expect(row("Automatic").getAttribute("aria-pressed")).toBe("true");
    expect(document.querySelector("section[aria-label='Your Computers'] [role=alert]")?.textContent).toBe(engine.refuses);
  });

  it("that is off keeps its row and its tick, and the models are there once another one is picked", async () => {
    const gone = settings({ away: "studio is off. Voice runs there.", preferences: undefined, models: undefined, voices: undefined });
    const engine = new Engine(list({ choice: "b", now: "", computers: [devbox, { ...studio, state: "off" }] }), off, gone);
    const { setup } = await runsOn(engine);
    expect(row("studio").getAttribute("aria-pressed")).toBe("true");
    expect(row("studio").disabled).toBe(false);
    expect(text()).not.toContain("Models on");
    expect(button("Open Network")).toBeUndefined(); // Automatic would take devbox
    engine.setup = status();
    await act(() => setup.refresh()); // it knows a moment before the settings do
    expect(text()).not.toContain("Models on");
    engine.settings_ = settings();
    await pick("Automatic");
    expect(text()).toContain("Models on devbox");
  });
});

describe("the page Voice", () => {
  it("keeps the Runs On helper visible while the choices scroll", async () => {
    await runsOn(new Engine(list()));
    const helper = [...document.querySelectorAll("p")].find((one) =>
      one.textContent?.startsWith("Pick the computer that hears you and speaks."),
    );
    expect(helper).toBeTruthy();
    expect(helper?.classList.contains("sticky")).toBe(true);
    expect(helper?.classList.contains("top-0")).toBe(true);
  });

  it.each([
    [off, "studio Is Off", "Voice runs there. Turn it on, or pick another computer."],
    [{ ...off, problem: { kind: "closed" as const, detail: "" } }, "studio Is Closed to Other Computers", "set Trust to Open"],
    [{ ...off, problem: { kind: "old" as const, detail: "" } }, "studio Needs a Newer Kollab", "Update Kollab there"],
    [status({ state: "unsupported" }), "Voice Cannot Run on This Computer", "Another of your computers can hear you and speak, or a server."],
  ] as [VoiceSetupStatus, string, string][])("says why nothing hears you, and opens the list: %#", async (now, title, line) => {
    const { setup, opened } = await show(new Engine(list(), now), () => <VoiceSetupPage onClose={() => undefined} />);
    expect(document.querySelector("h3")?.textContent).toBe(title);
    expect(text()).toContain(line);
    await press("Choose Where It Runs");
    expect(opened.settings).toBe(true);
    expect(setup.getView()).toMatchObject({ runsOn: true, page: false });
  });

  it("does not call the phone in your hand a computer", async () => {
    window.history.replaceState(null, "", "/relay/v1/phone/");
    await show(new Engine(list(), status({ state: "unsupported" })), () => <VoiceSetupPage onClose={() => undefined} />);
    expect(document.querySelector("h3")?.textContent).toBe("Voice Cannot Run on Your Computer");
    const failed = (error: string) => voiceNotice({ ...initialRoomState, state: "error", error }, true)?.line;
    expect(failed("Voice cannot run on this computer.")).toBe("Voice cannot run on your computer.");
    expect(failed("studio does not let this computer use its voice.")).toBe("studio does not let your computer use its voice.");
  });

  it("names both computers in a setup for another one", async () => {
    const setup = status({ state: "needed", downloaded: 5 * GB, total: 5.1 * GB, computer: "studio", here: false });
    const engine = new Engine(list(), setup);
    await show(engine, () => <VoiceSetupPage onClose={() => undefined} />);
    expect(text()).toContain("Talk to your agents instead of typing. studio hears you and speaks.");
    expect(text()).toContain("0.1 GB download, one time");
    expect(text()).toContain("Your voice goes to studio, your own computer, and stays there.");
    await press("Set Up Voice");
    expect(text()).toContain("studio hears you and speaks. Kollab gets both computers ready, only this once.");
  });

  it("comes back to the settings behind the list", async () => {
    const { setup, turn } = await show(new Engine(list()), () => null);
    act(() => setup.chooseComputer());
    expect(setup.getView().runsOn).toBe(true);
    await turn(false);
    expect(setup.getView().runsOn).toBe(false);
  });

  it("asks why when the computer went away while the settings are open, and keeps asking", async () => {
    const engine = new Engine(list(), off, settings({ away: "studio is off. Voice runs there." }));
    const { setup } = await show(engine, (api) => <VoiceSettingsPage api={api} runsOn={false} onNetwork={onNetwork} onProviders={null} />);
    expect(button("Carter")).toBeUndefined();
    expect(setup.getView().status?.state).toBe("away");
    engine.setup = status({ computer: "studio", here: false });
    await after(AWAY_MS);
    expect(setup.getView().status?.state).toBe("ready");
  });

  it.each([
    [{}, false, "MacIntel", "this Mac, picked by Kollab"], [{ picked: true }, false, "MacIntel", "this Mac"],
    [{}, true, "iPhone", "your Mac, picked by Kollab"], [{ here: false, picked: true }, false, "MacIntel", "your other Mac"],
    [{ here: false, picked: true }, false, "Win32", "your Mac"], [{ system: "Linux" }, false, "Linux x86_64", "this computer, picked by Kollab"],
  ] as [Partial<VoiceSettings>, boolean, string, string][])("says which computer it is: %#", (over, phone, platform, line) => {
    vi.spyOn(navigator, "platform", "get").mockReturnValue(platform);
    expect(computerNote(settings(over), phone)).toBe(line);
  });

  it("says where the voice goes", () => {
    expect(whereLine(settings({ computer: "studio", here: false }), false))
      .toBe("Your voice goes to studio, your own computer, and stays there. Only the words go to chatgpt.com.");
  });

  it("sends the person to that computer for a voice of their own", async () => {
    await show(new Engine(list(), status({ here: false, computer: "studio" }), settings({ here: false, computer: "studio" })),
      (api) => <VoiceSettingsPage api={api} runsOn={false} onNetwork={onNetwork} onProviders={null} />);
    await press("More for Agent Voice");
    expect(text()).toContain("Open Kollab on studio to add one.");
    expect(button("Choose File")).toBeUndefined();
  });
});

describe("the chat", () => {
  function Chat() {
    const microphone = useMicrophone();
    return <>{microphone && <VoiceButtons microphone={microphone} />}<VoiceNotice typed="" /></>;
  }
  const chat = (error: string) => () => (
    <VoiceRoomProvider api={{ json: vi.fn(async () => { throw new Error(error); }), request: vi.fn() } as unknown as EngineApi} sessionId="s1"><Chat /></VoiceRoomProvider>
  );

  it.each([
    ["Voice cannot run on this computer.", "Choose Where It Runs", status({ state: "unsupported" })],
    ["studio is off. Voice runs there.", "Change", off],
    ["studio does not let this computer use its voice.", "Change", off],
    ["studio needs a newer Kollab.", "Change", off],
  ])("says %j, and the button opens the list", async (error, name, now) => {
    const { setup, opened } = await show(new Engine(list(), now), chat(error));
    await press("Talk");
    expect(document.querySelector("[data-slot=aui_voice-notice]")?.textContent).toBe(`${error}${name}`);
    await press(name);
    expect(opened.settings).toBe(true);
    expect(setup.getView().runsOn).toBe(true);
    expect(document.querySelector("[data-slot=aui_voice-notice]")).toBeNull();
  });

  it("opens the setup when the press was faster than the news that voice is not here yet", async () => {
    const engine = new Engine(list(), status({ state: "ready" }));
    const { setup, opened } = await show(engine, chat("Voice is not set up yet."));
    engine.setup = status({ state: "needed", downloaded: 0, computer: "studio", here: false });
    await press("Talk");
    expect(opened.settings).toBe(true);
    expect(setup.getView()).toMatchObject({ page: true, runsOn: false });
    expect(engine.calls).toEqual(["POST /voice/setup/start"]);
    expect(document.querySelector("[data-slot=aui_voice-notice]")).toBeNull();
  });

  it.each([
    ["was off and is back", off, status({ computer: "studio", here: false })],
    ["is another one, and was ready before", status({ state: "running", computer: "studio", here: false }), status()],
    ["is another one than this, which cannot run voice", status({ state: "unsupported" }), status({ computer: "studio", here: false })],
  ])("does not celebrate a computer that %s", async (_, before, now) => {
    const engine = new Engine(list(), before);
    const { setup } = await show(engine, () => <VoiceSetupRing />);
    engine.setup = now;
    await act(() => setup.refresh());
    expect(setup.getView()).toMatchObject({ fresh: false, card: false });
    expect(document.querySelector("[data-testid=voice-setup-ring]")).toBeNull();
  });

  it("shows no ring for a computer that is off", async () => {
    await show(new Engine(list(), off), () => <VoiceSetupRing />);
    expect(document.querySelector("[data-testid=voice-setup-ring]")).toBeNull();
  });

  const room = (over: Partial<VoiceRoomState>): VoiceRoomState => ({ ...initialRoomState, state: "listening", micAvailable: true, ...over });

  it("says that it looks for the computer, and is not green meanwhile", () => {
    const looking = room({ state: "starting", detail: "Looking for studio" });
    expect(microphoneLook(looking)).toBe("starting");
    expect(setupLine(looking)).toBe("Looking for studio.");
    expect(microphoneLook(room({}))).toBe("on");
    expect(microphoneLook(room({ state: "starting", detail: "Loading turn detection" }))).toBe("on");
  });

  it("offers to start again when the computer does not come back", () => {
    expect(voiceNotice(room({ state: "error", error: "studio does not answer any more." })))
      .toMatchObject({ line: "studio does not answer any more.", button: "Start Again", does: "start" });
  });

  it("names the computer that ran out of memory", () => {
    expect(voiceNotice(room({ state: "resource_shortage", error: "MemoryError" }), false, "studio")?.line).toBe("studio ran out of memory.");
  });

  it("says where the voice goes in a talk", () => {
    const view = { remote_llm: true, remote_llm_host: "chatgpt.com" } as VoiceSessionView;
    const goes = goesTo({ computer: "studio", here: false }, false);
    expect(talkLine(view, false, goes))
      .toBe("Talk instead of typing. Your voice goes to studio, your own computer, and stays there. Only the words go to chatgpt.com.");
    expect(talkLine({ ...view, remote_llm: false }, false, goes)).toBe("Talk instead of typing. Your voice goes to studio, your own computer, and stays there.");
  });
});
