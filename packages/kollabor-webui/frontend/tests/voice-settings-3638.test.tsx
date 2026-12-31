// @vitest-environment jsdom
// Settings > Voice (#3638): every setting saves by itself, and the page is about the computer and the device it is on.
// tests/acceptance/voice-settings-3638.browser.mjs drives the whole page in a browser.
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import VoiceSettingsPage from "@/components/panels/VoiceSettingsPage";
import { listen, type Ear } from "@/voice/listen";
import { VoiceSetupContext } from "@/voice/setup-ring";
import { answersLine, kokoroName, whereLine, type Reading, type VoiceSettings } from "@/voice/voice-settings";
import { NO_SETUP, type VoiceSetup, type VoiceSetupStatus } from "@/voice/voice-setup";

vi.mock("@/voice/listen", () => ({ listen: vi.fn() }));
(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const here = (total: number) => ({ state: "ready" as const, problem: null, downloaded: total, total, use: false });
const away = (total: number) => ({ ...here(total), state: "needed" as const, downloaded: 0 });
const saved = (over: Partial<VoiceSettings> = {}): VoiceSettings => ({
  computer: "devbox", system: "Darwin", here: true, picked: false, away: null,
  preferences: {
    stt_engine: "parakeet", tts_engine: "vibevoice", vibevoice_voice: "Carter", vibevoice_steps: 5, vibevoice_cfg: 1.5,
    kokoro_voice: "af_heart", kokoro_speed: 1, speaker_gate: true, speaker_threshold: 0.35, context_lines: 10,
  },
  voices: { vibevoice: ["Carter", "Emma"], kokoro: ["af_heart", "bf_emma"] },
  own_voice: null, instructions: "Keep it short.", personality: "casual", reasoning: "chat", voiceprint: false,
  answers: { with: "Quick Talk", job: "voice", remote: true, host: "chatgpt.com" },
  models: { parakeet: here(2.5e9), whisper: away(148e6), vibevoice: here(2e9), kokoro: away(142e6), match: here(26e6) },
  ...over,
});

const READY = { ...NO_SETUP, status: { state: "ready", problem: null, computer: "devbox", here: true } as VoiceSetupStatus };

/** The engine's voice settings, as its routes answer. `held`: the answers wait until the test lets them go. */
class Engine {
  calls: string[] = [];
  refuses: string | null = null;
  held: (() => void)[] | null = null;
  reading: Reading[] = [];
  sound: number[] = [];
  constructor(public now: VoiceSettings) {}
  json = vi.fn(async (path: string, init: RequestInit = {}) => {
    const { method = "GET", body } = init;
    if (path === "/voice/computers") return {}; // tests/runs-on-904.test.tsx has them
    this.calls.push(`${method} ${path}${typeof body === "string" ? ` ${body}` : ""}`);
    if (this.refuses && method !== "GET") throw new Error(this.refuses);
    if (path === "/voice/voiceprint/sound") this.sound.push((body as Blob).size);
    if (path.startsWith("/voice/voiceprint") && method === "POST") return this.reading.length > 1 ? this.reading.shift() : this.reading[0];
    if (method === "PUT") {
      const { instructions, personality, reasoning, ...speech } = JSON.parse(String(body));
      const talk = Object.fromEntries(Object.entries({ instructions, personality, reasoning }).filter(([, value]) => value !== undefined));
      this.now = { ...this.now, ...talk, preferences: { ...this.now.preferences, ...speech } };
    }
    const answer = this.now;
    if (this.held) await new Promise<void>((go) => this.held!.push(go));
    return answer;
  });
  request = vi.fn(async (path: string, init: RequestInit = {}) => {
    this.calls.push(`${init.method} ${path}`);
    return new Response("{}");
  });
}

const roots: Root[] = [];
const played: string[] = [];
beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  vi.spyOn(HTMLMediaElement.prototype, "play").mockImplementation(async function (this: HTMLMediaElement) { played.push(this.src.split("/").pop()!); });
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => undefined);
});
afterEach(() => {
  act(() => roots.splice(0).forEach((root) => root.unmount()));
  document.body.innerHTML = "";
  played.length = 0;
  window.history.replaceState(null, "", "/");
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

const after = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));
const button = (name: string) => {
  const found = [...document.body.querySelectorAll<HTMLElement>("button")].find((one) => (one.getAttribute("aria-label") ?? one.textContent) === name);
  if (!found) throw new Error(`no button ${name}`);
  return found;
};
const press = async (name: string) => {
  act(() => button(name).click());
  await after(0);
};
const text = () => document.body.textContent ?? "";
const field = (label: string) => {
  const id = [...document.body.querySelectorAll("label")].find((one) => one.textContent === label)?.htmlFor;
  return document.getElementById(id ?? "") as HTMLInputElement | HTMLTextAreaElement;
};
const type = (label: string, value: string) => act(() => {
  const input = field(label);
  const proto = input instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
  Object.getOwnPropertyDescriptor(proto, "value")!.set!.call(input, value);
  input.dispatchEvent(new Event("input", { bubbles: true }));
});
const leave = async (label: string) => {
  act(() => field(label).dispatchEvent(new FocusEvent("focusout", { bubbles: true })));
  await after(0);
};

async function open(first: VoiceSettings = saved(), over: { runsOn?: boolean; remote?: boolean } = {}) {
  const engine = new Engine(first);
  const root = createRoot(document.body.appendChild(document.createElement("div")));
  roots.push(root);
  const onProviders = vi.fn();
  const ready = { getView: () => READY, subscribe: () => () => undefined, refresh: vi.fn(), shown: vi.fn() } as unknown as VoiceSetup;
  await act(async () => root.render(
    <VoiceSetupContext.Provider value={ready}><VoiceSettingsPage api={engine as unknown as EngineApi} runsOn={!!over.runsOn} onNetwork={() => undefined} onProviders={over.remote ? null : onProviders} /></VoiceSetupContext.Provider>,
  ));
  await after(0);
  engine.calls.length = 0;
  return { engine, close: () => act(() => root.unmount()), onProviders };
}

describe("saving", () => {
  it("shows a change at once, and an older answer never undoes a newer change", async () => {
    const { engine } = await open();
    engine.held = [];
    await press("Emma");
    await press("Professional");
    expect(button("Emma").getAttribute("aria-pressed")).toBe("true");
    expect(engine.calls).toEqual(['PUT /voice/settings {"vibevoice_voice":"Emma"}']); // the second waits for the first
    await act(async () => engine.held!.shift()!());
    await after(0);
    expect(engine.calls).toHaveLength(2);
    expect(button("Professional").getAttribute("aria-pressed")).toBe("true"); // the first answer still says Casual
    await act(async () => engine.held!.shift()!());
    await after(0);
    expect(button("Professional").getAttribute("aria-pressed")).toBe("true");
  });

  it("says under the setting why a change was not saved, and shows what is saved", async () => {
    const { engine } = await open();
    engine.refuses = "Kollab could not get this voice. Check the internet connection, then try again.";
    await press("Emma");
    const row = document.querySelector("section[aria-label='Agent Voice']")!;
    expect(row.querySelector("[role=alert]")?.textContent).toBe(engine.refuses);
    expect(button("Carter").getAttribute("aria-pressed")).toBe("true");
    engine.now = saved({ models: { ...saved().models, whisper: { ...away(148e6), state: "running" } } });
    await press("Emma"); // now a model comes too, so the page looks every second
    engine.json.mockRejectedValueOnce(new Error("The engine is starting."));
    await after(1000);
    expect(row.querySelector("[role=alert]")?.textContent).toBe(engine.refuses);
    engine.refuses = null;
    await press("Emma");
    expect(document.querySelector("[role=alert]")).toBeNull();
    expect(button("Emma").getAttribute("aria-pressed")).toBe("true");
  });

  it("says what is wrong when the engine does not answer, and tries again by itself", async () => {
    const engine = new Engine(saved());
    engine.json.mockRejectedValueOnce(new Error("The engine is starting."));
    const root = createRoot(document.body.appendChild(document.createElement("div")));
    roots.push(root);
    await act(async () => root.render(<VoiceSettingsPage api={engine as unknown as EngineApi} models={false} onModels={() => undefined} onProviders={null} />));
    await after(0);
    expect(text()).toBe("The engine is starting.");
    await after(1000);
    expect(button("Carter")).toBeTruthy();
    expect(text()).not.toContain("The engine is starting.");
  });

  it.each([
    ["8", 'PUT /voice/settings {"vibevoice_steps":8}'],
    [" 12 ", 'PUT /voice/settings {"vibevoice_steps":12}'],
    ["5", null], ["21", null], ["0", null], ["7.5", null], ["many", null], ["", null],
  ])("saves the number %j only when it fits", async (typed, call) => {
    const { engine } = await open();
    await press("More for Agent Voice");
    type("Steps", typed);
    await leave("Steps");
    expect(engine.calls).toEqual(call ? [call] : []);
    const wrong = !call && typed !== "5";
    expect(field("Steps").getAttribute("aria-invalid")).toBe(wrong ? "true" : null);
    if (wrong) expect(field("Steps").value).toBe(typed); // it stays, so it can be corrected
  });

  it("saves the instructions while the person types on, and the last words when Settings close", async () => {
    const { engine, close } = await open();
    await press("More for How It Talks");
    type("Instructions", "Talk like");
    await after(500);
    type("Instructions", "Talk like a pilot");
    await after(700);
    expect(engine.calls).toEqual([]);
    await after(100);
    expect(engine.calls).toEqual(['PUT /voice/settings {"instructions":"Talk like a pilot"}']);
    type("Instructions", "Talk like a pilot.");
    close();
    await after(0);
    expect(engine.calls.at(-1)).toBe('PUT /voice/settings {"instructions":"Talk like a pilot."}');
    expect(engine.calls).toHaveLength(2);
  });
});

describe("the voice", () => {
  it("plays what is pressed, in the picked voice", async () => {
    await open();
    await press("Emma");
    await press("Neutral");
    expect(played).toEqual(["emma.mp3", "emma-neutral.mp3"]);
  });

  it("plays Kokoro's voices too, in the picked way of talking", async () => {
    const preferences = { ...saved().preferences, tts_engine: "kokoro" as const };
    // The own voice is one of VibeVoice. It says nothing about Kokoro.
    const { engine } = await open(saved({ preferences, own_voice: "studio", models: { ...saved().models, kokoro: here(142e6) } }));
    await press("Emma");
    expect(document.querySelector("button[aria-pressed=true] .voice-bars")?.parentElement?.textContent).toBe("Emma");
    await press("Neutral");
    await press("Heart");
    expect(played).toEqual(["bf_emma-casual.mp3", "bf_emma-neutral.mp3", "af_heart-neutral.mp3"]);
    expect(engine.calls).toEqual(["bf_emma", "neutral", "af_heart"].map((pick) => (
      `PUT /voice/settings ${JSON.stringify(pick === "neutral" ? { personality: pick } : { kokoro_voice: pick })}`)));
  });

  it("shows no sound at Kokoro's Emma while the Emma of VibeVoice still speaks", async () => {
    const speaking = () => document.querySelector("[aria-label='Agent Voice'] .voice-bars")?.parentElement?.textContent;
    const { engine } = await open(saved({ models: { ...saved().models, kokoro: here(142e6) } }));
    await press("Emma");
    expect(speaking()).toBe("Emma");
    await press("More for Agent Voice");
    engine.now = { ...engine.now, preferences: { ...engine.now.preferences, tts_engine: "kokoro" } };
    await press("Kokoro");
    expect(text()).toContain("Heart");
    expect(speaking()).toBeUndefined();
  });

  it("plays nothing while a voice of one's own speaks: Kollab has no sound of it, and no other voice stands in", async () => {
    const speak = vi.fn();
    vi.stubGlobal("speechSynthesis", { cancel: vi.fn(), speak });
    vi.stubGlobal("SpeechSynthesisUtterance", class {});
    const { engine } = await open(saved({ own_voice: "studio" }));
    await press("Neutral");
    expect(played).toEqual([]);
    expect(speak).not.toHaveBeenCalled();
    expect(engine.calls).toEqual(['PUT /voice/settings {"personality":"neutral"}']);
  });

  it("goes back to the speaker that is here while the other one comes", async () => {
    const coming = { ...away(142e6), state: "running" as const, downloaded: 71e6, use: true };
    const { engine } = await open(saved({ models: { ...saved().models, kokoro: coming } }));
    await press("More for Agent Voice");
    expect(text()).toContain("Downloading Kokoro");
    expect(text()).toContain("VibeVoice speaks until it is here.");
    engine.now = saved({ models: { ...saved().models, kokoro: { ...coming, use: false } } });
    await press("VibeVoice");
    expect(engine.calls).toEqual(['POST /voice/models/vibevoice {"use":true}']);
    expect(field("Steps")).toBeTruthy();
    expect(text()).not.toContain("Downloading Kokoro");
  });

  it("looks every second while a model comes, and not after", async () => {
    const coming = { ...away(148e6), state: "running" as const, downloaded: 74e6 };
    const { engine } = await open(saved({ models: { ...saved().models, whisper: coming } }), { runsOn: true });
    expect(document.querySelector("[role=progressbar]")?.getAttribute("aria-valuenow")).toBe("50");
    await after(2000);
    expect(engine.calls).toHaveLength(2);
    engine.now = saved({ models: { ...saved().models, whisper: here(148e6) } });
    await after(1000);
    expect(button("Use Whisper Base")).toBeTruthy();
    await after(5000);
    expect(engine.calls).toHaveLength(3);
  });

  it("says what stopped a download, and what is kept", async () => {
    const stopped = { ...away(148e6), state: "error" as const, downloaded: 92e6, problem: { kind: "space" as const, detail: "", needed: 2e8, free: 1e8 } };
    const { engine } = await open(saved({ models: { ...saved().models, whisper: stopped } }), { runsOn: true });
    expect(document.querySelector("[data-model=whisper] [role=status]")?.textContent).toMatch(/Not Enough Space\./);
    await press("Check Again");
    expect(engine.calls).toEqual(['POST /voice/models/whisper {"use":false}']);
  });
});

describe("recording your voice", () => {
  const heard = (bytes: number) => vi.mocked(listen).mock.lastCall![0]!(new Uint8Array(bytes));
  const ear = (): Ear => ({ level: () => 0, stop: vi.fn() });

  it("shows the text once Kollab listens, sends what this microphone hears, and says so when it is done", async () => {
    const { engine } = await open();
    const mine = ear();
    vi.mocked(listen).mockResolvedValue(mine);
    const reads = { state: "reading" as const, detail: "", seconds: 12, target: 30 };
    engine.reading = [{ state: "preparing", detail: "", seconds: 0, target: 30 }, reads, reads, { state: "done", detail: "" }];
    await press("Record Your Voice");
    expect(text()).toContain("Getting Ready");
    expect(text()).not.toContain("On quiet mornings");
    heard(16_000);
    await after(500);
    expect(text()).toContain("On quiet mornings");
    expect(text()).toContain("12 of 30 seconds");
    heard(70_000); // a slow moment: more than the engine takes at once
    engine.now = saved({ voiceprint: true });
    await after(1000);
    expect(engine.sound).toEqual([16_000, 64_000, 6_000]);
    expect(mine.stop).toHaveBeenCalled();
    expect(text()).toContain("Kollab knows your voice. It did not keep the recording.");
    await press("Delete");
    expect(engine.calls.at(-1)).toBe("DELETE /voice/voiceprint");
  });

  it.each([
    [{ state: "stopped", detail: "" }, "The recording stopped, because voice was used in a chat."],
    [{ state: "error", detail: "Kollab heard no voice. Read the text out loud." }, "Kollab heard no voice. Read the text out loud."],
  ] as [Reading, string][])("says why it ended: %j", async (end, line) => {
    const { engine } = await open();
    vi.mocked(listen).mockResolvedValue(ear());
    engine.reading = [{ state: "reading", detail: "", seconds: 1, target: 30 }, end];
    await press("Record Your Voice");
    heard(16_000);
    await after(500);
    expect(document.querySelector("[role=alert]")?.textContent).toBe(line);
    expect(button("Record Your Voice")).toBeTruthy();
  });

  it.each(["Cancel", "closing Settings", "switching Only My Voice off"])("ends with %s, and the engine forgets what it heard", async (how) => {
    const { engine, close } = await open();
    const mine = ear();
    vi.mocked(listen).mockResolvedValue(mine);
    engine.reading = [{ state: "reading", detail: "", seconds: 1, target: 30 }];
    await press("Record Your Voice");
    if (how === "Cancel") await press("Cancel");
    else if (how === "closing Settings") close();
    else await press("Only My Voice");
    expect(mine.stop).toHaveBeenCalled();
    expect(engine.calls).toContain("DELETE /voice/voiceprint/reading");
    const calls = engine.calls.length;
    await after(3000);
    expect(engine.calls).toHaveLength(calls);
  });

  it("says what to do when the microphone is blocked, and starts once it is allowed", async () => {
    const { engine } = await open();
    engine.reading = [{ state: "reading", detail: "", seconds: 0, target: 30 }];
    vi.mocked(listen).mockRejectedValueOnce(new DOMException("no", "NotAllowedError")).mockResolvedValue(ear());
    await press("Record Your Voice");
    expect(text()).toContain("The microphone is blocked.");
    expect(engine.calls).toEqual([]); // no talk ended for it
    await press("Allow Microphone");
    expect(text()).toContain("Read This Out Loud");
    expect(text()).not.toContain("The microphone is blocked.");
  });
});

describe("the words", () => {
  const with_ = (answers: Partial<VoiceSettings["answers"]>) => saved({ answers: { ...saved().answers, ...answers } });
  it.each([
    ["remote", with_({}), false, "Your voice stays on this computer. Only the words go to chatgpt.com."],
    ["remote, on a phone", with_({}), true, "Your voice goes to devbox, your own computer, and stays there. Only the words go to chatgpt.com."],
    ["the host is not known", with_({ host: null }), false, "Your voice stays on this computer. Only the words go to the agent's model."],
    ["local", with_({ remote: false }), false, "Your voice and your words stay on this computer."],
    ["local, on a phone", with_({ remote: false }), true, "Your voice goes to devbox, your own computer, and stays there."],
  ])("say where the voice and the words go: %s", (_, settings, phone, line) => expect(whereLine(settings, phone)).toBe(line));

  it.each([
    [with_({}), "with Quick Talk, your pick in the Voice column"],
    [with_({ job: "default" }), "with Quick Talk, your pick in the Default column"],
    [with_({ with: null }), "with its own model"],
  ])("say who answers", (settings, line) => expect(answersLine(settings)).toBe(line));

  it("give Kokoro's voices their names", () => expect(["af_heart", "bm_george"].map(kokoroName)).toEqual(["Heart", "George"]));

  it("are about the phone on a phone", async () => {
    window.history.replaceState(null, "", "/relay/v1/phone/");
    await open();
    expect(document.querySelector("section[aria-label='Runs On']")?.textContent).toContain("devboxyour Mac, picked by Kollab");
  });

  it("offer no way to another computer's Providers", async () => {
    const { onProviders } = await open();
    await press("Change in Providers");
    expect(onProviders).toHaveBeenCalled();
    act(() => roots.splice(0).forEach((root) => root.unmount()));
    document.body.innerHTML = "";
    await open(saved(), { remote: true });
    expect(text()).toContain("with Quick Talk");
    expect(text()).not.toContain("Change in Providers");
  });
});
