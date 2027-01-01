// @vitest-environment jsdom
// Settings > Voice > Runs On > Somewhere Else (#3685): a server that hears and speaks in place of the person's computers,
// and what the other pages say then. tests/acceptance/voice-runs-on-904.browser.mjs drives the whole app in a browser.
import { act, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import VoiceSettingsPage from "@/components/panels/VoiceSettingsPage";
import VoiceSetupPage from "@/components/panels/VoiceSetupPage";
import { onPhone, talkLine, voiceNotice } from "@/voice/microphone";
import { initialRoomState } from "@/voice/room-state";
import { VoiceSetupContext } from "@/voice/setup-ring";
import type { VoiceSessionView } from "@/voice/types";
import type { ServerFields, ServerKind, VoiceComputer, VoiceComputers } from "@/voice/voice-computers";
import { computerNote, whereLine, type VoiceSettings } from "@/voice/voice-settings";
import { goesTo, VoiceSetup, type VoiceServer, type VoiceSetupStatus } from "@/voice/voice-setup";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const HOST = "voice.example.com";
const devbox: VoiceComputer = { id: "a", name: "devbox", here: true, system: "Darwin", apple_chip: true, state: "ready", downloaded: 5e9, total: 5e9 };
const saved = (over: Partial<VoiceServer> = {}): VoiceServer => ({
  way: "api", address: `https://${HOST}/v1`, speak_address: "", hearing_model: "ear", speaking_model: "mouth", voice: "anna",
  host: HOST, company: false, has_key: true, has_secret: false, ...over,
});
const service = saved({ address: "https://api.example.com/v1", host: "api.example.com", company: true });
const list = (over: Partial<VoiceComputers> = {}): VoiceComputers => ({
  choice: "", now: "a", automatic: "a", computers: [devbox], servers: { server: null, online: null }, ...over,
});
const status = (over: Partial<VoiceSetupStatus> = {}): VoiceSetupStatus => ({
  state: "ready", problem: null, downloaded: 5e9, total: 5e9, seconds_left: null, parts: {}, computer: "devbox", here: true, voice: "Carter", ...over,
});
const model = { state: "ready" as const, problem: null, downloaded: 1e8, total: 1e8, use: false };
const answers = { with: null, job: "default" as const, remote: true, host: "chatgpt.com" };
const settings = {
  computer: "devbox", system: "Darwin", here: true, picked: false, away: null,
  preferences: {
    stt_engine: "parakeet", tts_engine: "vibevoice", vibevoice_voice: "Carter", vibevoice_steps: 5, vibevoice_cfg: 1.5,
    kokoro_voice: "af_heart", kokoro_speed: 1, speaker_gate: false, speaker_threshold: 0.35, context_lines: 10,
  },
  voices: { vibevoice: ["Carter"], kokoro: ["af_heart"] },
  own_voice: null, instructions: "", personality: "casual", reasoning: "chat", voiceprint: false, answers,
  models: { parakeet: model, whisper: model, vibevoice: model, kokoro: model, match: model },
} satisfies VoiceSettings as VoiceSettings;
/** What the engine says of the settings and the setup while a server hears and speaks: no preferences, voices or models. */
const served = (server: VoiceServer) => ({
  computer: server.host, system: "", here: false, picked: true, away: null, server, instructions: "", personality: "casual", reasoning: "chat", answers,
}) as unknown as VoiceSettings;
const setupOf = (server: VoiceServer, over: Partial<VoiceSetupStatus> = {}) =>
  status({ computer: server.host, here: false, voice: null, server, downloaded: 1.4e8, total: 1.4e8, ...over });

/** The engine. `test` decides what a server is worth. */
class Engine {
  calls: string[] = [];
  asked: ServerFields[] = [];
  test: () => Promise<void> = async () => undefined;
  constructor(public computers = list(), public setup = status(), public settings_ = settings) {}
  use(id: string) {
    const server = this.computers.servers?.[id as ServerKind];
    this.computers = { ...this.computers, choice: id, now: id || "a" };
    this.settings_ = server ? served(server) : settings;
    this.setup = server ? setupOf(server) : status();
  }
  json = vi.fn(async (path: string, { method = "GET", body }: RequestInit = {}) => {
    if (method !== "GET") this.calls.push(`${method} ${path}`);
    const [, kind] = /^\/voice\/servers\/(server|online)$/.exec(path) ?? [];
    if (kind && method === "POST") {
      const fields = JSON.parse(String(body)) as ServerFields;
      this.asked.push(fields);
      await this.test();
      const { key, secret, ...rest } = fields;
      const before = this.computers.servers![kind as ServerKind];
      const host = new URL(fields.address).hostname;
      const next = { ...rest, host, company: kind === "online", has_key: !!(key ?? before?.has_key), has_secret: !!(secret ?? before?.has_secret) };
      this.computers = { ...this.computers, servers: { ...this.computers.servers!, [kind]: next } };
      this.use(kind);
      return this.computers;
    }
    if (kind) {
      this.computers = { ...this.computers, servers: { ...this.computers.servers!, [kind]: null } };
      if (this.computers.choice === kind) this.use("");
      return this.computers;
    }
    if (path === "/voice/computers") {
      if (method === "PUT") this.use(JSON.parse(String(body)).id);
      return this.computers;
    }
    if (method === "PUT") this.settings_ = { ...this.settings_, ...JSON.parse(String(body)) };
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
const region = (name: string) => document.querySelector(`section[aria-label="${name}"]`)!;
const form = (name = "Your Own Server") => document.querySelector<HTMLFormElement>(`form[aria-label="${name}"]`);
const button = (name: string) => [...document.querySelectorAll<HTMLButtonElement>("button")].find((one) => (one.getAttribute("aria-label") ?? one.textContent) === name)!;
const row = (name: string) => [...document.querySelectorAll<HTMLButtonElement>("li button[aria-pressed]")].find((one) => one.textContent!.startsWith(name))!;
const press = async (one: HTMLElement) => {
  act(() => one.click());
  await after(0);
};
const labels = () => [...form()!.querySelectorAll("label")].map((one) => one.textContent);
const input = (label: string, within = form()!) =>
  document.getElementById([...within.querySelectorAll("label")].find((one) => one.textContent === label)!.htmlFor) as HTMLInputElement;
const type = (label: string, value: string, within = form()!) => act(() => {
  const one = input(label, within);
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(one, value);
  one.dispatchEvent(new Event("input", { bubbles: true }));
});
const wrong = () => document.querySelector("form [role=alert]")?.textContent;
const says = () => document.querySelector("form [role=status]")?.textContent;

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
  return setup;
}
const page = (engine: Engine, runsOn = true) =>
  show(engine, (api) => <VoiceSettingsPage api={api} runsOn={runsOn} onNetwork={() => undefined} onProviders={null} />);

describe("the group Somewhere Else", () => {
  it("has two rows, and a press shows what Kollab needs to know", async () => {
    const engine = new Engine();
    await page(engine);
    expect(row("Your Own Server").textContent).toBe("Your Own ServerA server with a graphics card, yours or your company'sNot set up");
    expect(row("Online Service").textContent).toBe("Online ServiceAnother company hears you and speaksNot set up");
    expect(form()).toBeNull();
    await press(row("Your Own Server"));
    expect(row("Your Own Server").getAttribute("aria-expanded")).toBe("true");
    expect(row("Your Own Server").getAttribute("aria-pressed")).toBe("false");
    expect(says()).toBe("Kollab uses it once the test passes.");
    expect(button("Remove")).toBeUndefined();
    await press(row("Your Own Server"));
    expect(form()).toBeNull();
    expect(engine.calls).toEqual([]); // looking at it changes nothing
  });

  it("is not there with an engine that knows no servers", async () => {
    await page(new Engine(list({ servers: undefined })));
    expect(row("devbox")).toBeTruthy();
    expect(region("Somewhere Else")).toBeNull();
  });

  it("asks for what each way needs", async () => {
    await page(new Engine());
    await press(row("Your Own Server"));
    expect([...form()!.querySelectorAll("[role=group] button")].map((one) => one.textContent)).toEqual(["LiveKit", "API", "WebSocket"]);
    expect(labels()).toEqual(["Address", "API Key", "Hearing Model", "Speaking Model", "Voice"]);
    await press(button("WebSocket"));
    expect(labels()).toEqual(["Address for Hearing", "Address for Speaking", "API Key", "Voice"]);
    await press(button("LiveKit"));
    expect(labels()).toEqual(["Address", "API Key", "API Secret", "Hearing Model", "Speaking Model", "Voice"]);
    expect([input("API Key").type, input("API Secret").type, input("Address").type]).toEqual(["password", "password", "text"]);
  });

  it("starts an online service with one that has both halves", async () => {
    const engine = new Engine();
    await page(engine);
    await press(row("Online Service"));
    const online = form("Online Service")!;
    expect(online.querySelector("[role=group]")).toBeNull(); // companies have the API
    expect(online.textContent).toContain("pay there for what you use");
    type("API Key", "k1", online);
    await press(button("Test"));
    expect(engine.asked).toEqual([{
      way: "api", address: "https://openrouter.ai/api/v1", speak_address: "", hearing_model: "nvidia/parakeet-tdt-0.6b-v3",
      speaking_model: "hexgrad/kokoro-82m", voice: "af_heart", key: "k1", secret: "",
    }]);
    expect(text()).toContain("Your voice goes to openrouter.ai, a company's service.");
  });
});

describe("a test", () => {
  const fill = async () => {
    await press(row("Your Own Server"));
    type("Address", `https://${HOST}/v1`);
    type("API Key", "k1");
  };

  it("that passes moves voice there, and everything about voice is asked again", async () => {
    const engine = new Engine();
    await page(engine);
    expect(text()).toContain("Models on devbox");
    await fill();
    type("Voice", "anna");
    await press(button("Test"));
    expect(engine.calls).toEqual(["POST /voice/servers/server"]);
    expect(engine.asked).toEqual([{ way: "api", address: `https://${HOST}/v1`, speak_address: "", hearing_model: "", speaking_model: "", voice: "anna", key: "k1", secret: "" }]);
    expect(row("Your Own Server").getAttribute("aria-pressed")).toBe("true");
    expect(says()).toBe("It hears and speaks");
    expect(input("API Key").value).toBe(""); // the page has the key no more
    expect(input("API Key").placeholder).toMatch(/^•+$/);
    expect(text()).toContain(`Your voice goes to ${HOST}, your own server.`);
    expect(text()).not.toContain("Models on");
    type("Voice", "bert");
    expect(says()).toBe("Kollab uses it once the test passes.");
  });

  it("that fails says why, and changes nothing", async () => {
    const engine = new Engine();
    engine.test = async () => { throw new Error(`${HOST} does not accept this API key.`); };
    await page(engine);
    await fill();
    await press(button("Test"));
    expect(wrong()).toBe(`${HOST} does not accept this API key.`);
    expect(row("Automatic").getAttribute("aria-pressed")).toBe("true");
    expect(input("Address").value).toBe(`https://${HOST}/v1`);
    expect(input("API Key").value).toBe("k1");
    type("API Key", "k2");
    expect(wrong()).toBeUndefined();
  });

  it("runs once at a time, and what is typed meanwhile does not count", async () => {
    let end = () => {};
    const engine = new Engine();
    engine.test = () => new Promise((passed) => { end = passed; });
    await page(engine);
    await fill();
    await press(button("Test"));
    expect(button("Testing").getAttribute("aria-disabled")).toBe("true");
    expect(input("Address").readOnly).toBe(true);
    await press(button("Testing"));
    await press(button("LiveKit"));
    expect(labels()).toHaveLength(5);
    end();
    await after(0);
    expect(engine.calls).toEqual(["POST /voice/servers/server"]);
    expect(says()).toBe("It hears and speaks");
  });

  it("does not win over what the person pressed later", async () => {
    let end = () => {};
    const engine = new Engine();
    engine.test = () => new Promise((passed) => { end = passed; });
    await page(engine);
    await fill();
    await press(button("Test"));
    await press(row("devbox"));
    expect(row("devbox").getAttribute("aria-pressed")).toBe("true");
    end();
    await after(0);
    expect(engine.calls).toEqual(["POST /voice/servers/server", "PUT /voice/computers"]);
    expect(engine.computers.choice).toBe("a");
    expect(row("devbox").getAttribute("aria-pressed")).toBe("true");
    expect(row("Your Own Server").textContent).toContain(HOST); // saved, for later
  });
});

describe("a saved server", () => {
  const own = () => list({ servers: { server: saved(), online: null } });

  it("is picked with one press, and names itself while it is not", async () => {
    const engine = new Engine(own());
    await page(engine);
    expect(row("Your Own Server").textContent).toBe(`Your Own Server${HOST}`);
    await press(row("Your Own Server"));
    expect(engine.calls).toEqual(["PUT /voice/computers"]);
    expect(row("Your Own Server").textContent).toBe("Your Own ServerA server with a graphics card, yours or your company's");
    expect(input("Speaking Model").value).toBe("mouth");
    expect(says()).toBe(""); // nobody has tried it just now
  });

  it("keeps its key unless another one is typed", async () => {
    const engine = new Engine(own());
    await page(engine);
    await press(row("Your Own Server"));
    await press(button("Test"));
    type("API Key", "k2");
    await press(button("Test"));
    type("API Key", "k3");
    type("API Key", "");
    expect(input("API Key").placeholder).toBe("");
    await press(button("Test"));
    expect(engine.asked.map(({ key }) => key)).toEqual([null, "k2", ""]);
  });

  it("does not take the key of one way for another", async () => {
    const engine = new Engine(own());
    await page(engine);
    await press(row("Your Own Server"));
    await press(button("LiveKit"));
    expect(input("API Key").placeholder).toBe("");
    await press(button("Test"));
    expect(engine.asked[0]).toMatchObject({ way: "livekit", key: "", secret: "" });
  });

  it("shows its fields unless another row is open", async () => {
    const engine = new Engine(own());
    engine.use("server");
    await page(engine);
    expect(input("Address").value).toBe(`https://${HOST}/v1`);
    await press(row("Online Service"));
    expect([form(), !!form("Online Service")]).toEqual([null, true]);
    expect(row("Your Own Server").textContent).toBe(`Your Own Server${HOST}`);
    expect(row("Your Own Server").getAttribute("aria-pressed")).toBe("true");
    await press(row("Online Service"));
    expect([!!form(), form("Online Service")]).toEqual([true, null]);
  });

  it("keeps what was typed while another row is open", async () => {
    await page(new Engine());
    await press(row("Your Own Server"));
    type("Address", "voice.example.com");
    await press(row("Online Service"));
    expect(form()).toBeNull();
    await press(row("Your Own Server"));
    expect(input("Address").value).toBe("voice.example.com");
  });

  it("is forgotten with Remove, and Kollab picks again", async () => {
    const engine = new Engine(own());
    await page(engine);
    await press(row("Your Own Server"));
    await press(button("Remove"));
    expect(engine.calls.at(-1)).toBe("DELETE /voice/servers/server");
    expect(row("Automatic").getAttribute("aria-pressed")).toBe("true");
    expect(row("Your Own Server").textContent).toContain("Not set up");
    expect(input("Address").value).toBe("");
  });

  it("keeps what was pressed last while the answer to an older press comes", async () => {
    const engine = new Engine(own());
    const answers: (() => void)[] = [];
    const real = engine.json.getMockImplementation()!;
    engine.json.mockImplementation(async (path, init) => {
      if (init?.method === "PUT") await new Promise<void>((done) => answers.push(done));
      return real(path, init);
    });
    await page(engine);
    await press(row("Your Own Server"));
    await press(row("Automatic"));
    for (const older of [true, false]) {
      answers.shift()!();
      await after(0);
      expect(row("Automatic").getAttribute("aria-pressed"), older ? "the older answer" : "the last one").toBe("true");
      expect(row("Your Own Server").getAttribute("aria-pressed")).toBe("false");
    }
    expect(engine.computers.choice).toBe("");
  });

  it("brings what this computer needs for a talk", async () => {
    const engine = new Engine(own());
    engine.use("server");
    engine.setup = setupOf(saved(), { state: "needed", downloaded: 0 });
    const setup = await page(engine);
    await press(button("Download, 0.1 GB"));
    expect(engine.calls).toEqual(["POST /voice/setup/start"]);
    engine.setup = setupOf(saved(), { state: "running", downloaded: 7e7 });
    await act(() => setup.refresh());
    expect(document.querySelector(`[data-computer="${HOST}"] [role=progressbar]`)?.getAttribute("aria-valuenow")).toBe("50");
  });

  it("needs no Mac", async () => {
    const engine = new Engine(list({ automatic: "", computers: [{ ...devbox, system: "Linux", apple_chip: false, state: "unsupported" }], servers: { server: saved(), online: null } }));
    engine.use("");
    engine.computers.now = "";
    engine.setup = status({ state: "unsupported" });
    await page(engine);
    expect(text()).toContain("Voice needs a Mac with an Apple chip that is on.");
    await press(row("Your Own Server"));
    expect(text()).not.toContain("Voice needs a Mac");
  });
});

describe("the other pages with a server", () => {
  const engineWith = (server: VoiceServer) => {
    const kind = server.company ? "online" : "server";
    const engine = new Engine(list({ servers: { server: null, online: null, [kind]: server } }));
    engine.use(kind);
    return engine;
  };

  it("say on Voice what a server has, and what only a computer has", async () => {
    const engine = engineWith(saved());
    await page(engine, false);
    expect(region("Agent Voice").textContent).toBe(`Agent Voiceannafrom ${HOST}`);
    expect(region("Only My Voice").textContent).toBe("Only My VoiceWorks when one of your computers hears you.");
    expect(region("Runs On").textContent).toBe(`Runs On${HOST}your own serverChange`);
    expect(text()).toContain(`Your voice goes to ${HOST}, your own server. Only the words go to chatgpt.com.`);
    const played = vi.spyOn(HTMLMediaElement.prototype, "play");
    await press(button("Professional"));
    expect(engine.settings_.personality).toBe("professional");
    expect(played).not.toHaveBeenCalled(); // no sample is in the server's voice
  });

  it("say so when the server picks its own voice", async () => {
    await page(engineWith(saved({ voice: "" })), false);
    expect(region("Agent Voice").textContent).toBe(`Agent VoiceIts ownfrom ${HOST}`);
  });

  it("say in the setup that only this computer gets ready", async () => {
    const engine = engineWith(service);
    engine.setup = setupOf(service, { state: "running", downloaded: 1e7 });
    await show(engine, () => <VoiceSetupPage onClose={() => undefined} />);
    expect(text()).toContain("api.example.com hears you and speaks. Kollab gets this computer ready, only this once. You can close this meanwhile.");
    expect(text()).toContain("Your voice goes to api.example.com, a company's service.");
    expect(text()).not.toContain("Pick a Voice");
  });

  it.each(["needed", "running", "paused", "error"] as const)("leave the setup of a Mac for a server: %s", async (state) => {
    const problem = state === "error" ? { kind: "internet" as const, detail: "" } : null;
    const setup = await show(new Engine(list(), status({ state, problem, downloaded: 1e9 })), () => <VoiceSetupPage onClose={() => undefined} />);
    await press(button("Choose Where It Runs"));
    expect(setup.getView()).toMatchObject({ runsOn: true, page: false });
  });

  it("have nothing to leave once voice is ready", async () => {
    await show(new Engine(), () => <VoiceSetupPage onClose={() => undefined} />);
    expect(text()).toContain("Voice Is Ready");
    expect(button("Choose Where It Runs")).toBeUndefined();
  });

  it("say where the voice goes", () => {
    const words = { remote_llm: true, remote_llm_host: "chatgpt.com" } as VoiceSessionView;
    const goes = goesTo(setupOf(saved()), false);
    expect(goes).toBe(`${HOST}, your own server`);
    expect(talkLine(words, false, goes)).toBe(`Talk instead of typing. Your voice goes to ${HOST}, your own server. Only the words go to chatgpt.com.`);
    expect(talkLine({ ...words, remote_llm: false }, false, goes)).toBe(`Talk instead of typing. Your voice goes to ${HOST}, your own server.`);
    expect(whereLine(served(service), true)).toBe("Your voice goes to api.example.com, a company's service. Only the words go to chatgpt.com.");
    expect(computerNote(served(service), false)).toBe("a company's service");
  });

  it("lead to the fields when the saved key cannot be read", () => {
    const error = `Kollab cannot read its API key for ${HOST}. Type it again.`;
    expect(voiceNotice({ ...initialRoomState, state: "error", error })).toEqual({ line: error, button: "Change", does: "choose" });
  });

  it("do not call a phone a computer", async () => {
    expect(onPhone("localhost does not answer. That is this computer itself.")).toBe("localhost does not answer. That is your computer itself.");
    window.history.replaceState(null, "", "/relay/v1/phone/");
    const engine = new Engine();
    engine.test = async () => { throw new Error(`This computer does not trust the certificate of ${HOST}.`); };
    await page(engine);
    await press(row("Your Own Server"));
    await press(button("Test"));
    expect(wrong()).toBe(`Your computer does not trust the certificate of ${HOST}.`);
  });
});
