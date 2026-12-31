// @vitest-environment jsdom
// The computer's voice setup: the microphone opens it, the ring shows how far it is, a page in Settings explains it (#2976).
import { act, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { composerButtons } from "@/components/assistant-ui/thread";
import VoiceSetupPage from "@/components/panels/VoiceSetupPage";
import { VoiceSetupContext, VoiceSetupRing } from "@/voice/setup-ring";
import { VoiceButtons } from "@/voice/voice-buttons";
import { useMicrophone, VoiceRoomProvider } from "@/voice/voice-room";
import { CARD_MS, POLL_MS, roughly, timeLeft, trouble, VoiceSetup, type VoiceSetupStatus } from "@/voice/voice-setup";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const GB = 1e9;
const status = (over: Partial<VoiceSetupStatus> = {}): VoiceSetupStatus => ({
  state: "running", problem: null, downloaded: 2.2 * GB, total: 5 * GB, seconds_left: 230, computer: "devbox", here: true, voice: "Carter",
  parts: {
    support: { downloaded: 0.4 * GB, total: 0.5 * GB },
    hearing: { downloaded: 1 * GB, total: 2.5 * GB },
    speaking: { downloaded: 0.8 * GB, total: 2 * GB },
  },
  ...over,
});
const needed = () => status({ state: "needed", downloaded: 0, seconds_left: null });
const ready = () => status({ state: "ready", downloaded: 5 * GB, seconds_left: null });

/** The engine's setup, as its routes answer. */
class Engine {
  calls: string[] = [];
  away = false;
  constructor(public now: VoiceSetupStatus) {}
  json = vi.fn(async (path: string, init: RequestInit = {}) => {
    this.calls.push(`${init.method ?? "GET"} ${path}${init.body ? ` ${init.body}` : ""}`);
    if (this.away) throw new Error("fetch failed");
    if (path.endsWith("/start")) this.now = { ...this.now, state: "running", problem: null };
    if (path.endsWith("/pause")) this.now = { ...this.now, state: "paused" };
    if (path.endsWith("/voice/setup/voice")) this.now = { ...this.now, voice: JSON.parse(String(init.body)).voice };
    return this.now;
  });
}

const roots: Root[] = [];
let endWatch = () => {};
beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: false, media: query, addEventListener: () => undefined, removeEventListener: () => undefined,
  }));
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
});
afterEach(() => {
  act(() => roots.splice(0).forEach((root) => root.unmount()));
  endWatch();
  document.body.innerHTML = "";
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

const after = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));
const press = (button: Element | undefined | null) => act(async () => {
  if (!button) throw new Error("no such button");
  button.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true }));
  await vi.advanceTimersByTimeAsync(0);
});

/** The app: Settings that open and close, one setup, and whatever the test puts on the screen. */
async function open(first: VoiceSetupStatus, screen: ReactNode = <VoiceSetupRing />) {
  const engine = new Engine(first);
  const settings = { open: false };
  const turn = (next: boolean) => { settings.open = next; setup.settings(next); };
  const setup: VoiceSetup = new VoiceSetup(engine as unknown as EngineApi, { open: () => turn(true), close: () => turn(false) });
  const root = createRoot(document.body.appendChild(document.createElement("div")));
  roots.push(root);
  endWatch = setup.watch();
  await act(async () => root.render(<VoiceSetupContext.Provider value={setup}>{screen}</VoiceSetupContext.Provider>));
  await after(0);
  const text = () => document.body.textContent ?? "";
  const button = (name: string) => [...document.body.querySelectorAll("button")]
    .find((one) => (one.getAttribute("aria-label") ?? one.textContent) === name);
  const ring = () => document.body.querySelector<HTMLElement>("[data-testid=voice-setup-ring]");
  return { engine, setup, settings, closeSettings: () => act(async () => turn(false)), text, button, ring };
}

describe("the first press of the microphone", () => {
  function Chat() {
    const microphone = useMicrophone();
    return microphone && <VoiceButtons microphone={microphone} />;
  }
  const chat = (api: unknown) => (
    <VoiceRoomProvider api={api as EngineApi} sessionId="s1"><Chat /></VoiceRoomProvider>
  );
  const noTalk = () => ({ json: vi.fn(async () => { throw new Error("busy"); }), request: vi.fn() });

  it("opens the setup in Settings and begins the download, and starts no talk", async () => {
    const api = noTalk();
    const app = await open(needed(), chat(api));
    expect(app.button("Talk")).toBeTruthy();
    expect(document.querySelector(".voice-ring")).toBeNull();
    await press(app.button("Talk"));
    expect(app.settings.open).toBe(true);
    expect(app.setup.getView().page).toBe(true);
    expect(app.engine.calls).toEqual(["GET /voice/setup", "POST /voice/setup/start"]);
    expect(api.json).not.toHaveBeenCalled();
  });

  it("shows the ring around the microphone from then on, and a press opens the page again", async () => {
    const app = await open(status(), chat(noTalk()));
    const [, filled] = document.querySelectorAll(".voice-ring circle");
    expect(filled.getAttribute("stroke-dasharray")).toMatch(/^49\.7\d* /); // 2.2 of 5.0 around the circle
    await press(app.button("Voice setup"));
    expect(app.settings.open).toBe(true);
    expect(app.engine.calls).toEqual(["GET /voice/setup"]); // it runs already
  });

  it("does not go on by itself with a setup that the person paused", async () => {
    const app = await open(status({ state: "paused" }), chat(noTalk()));
    expect(document.querySelector(".voice-ring .stroke-muted-foreground")).toBeTruthy();
    await press(app.button("Voice setup"));
    expect(app.settings.open).toBe(true);
    expect(app.engine.calls).toEqual(["GET /voice/setup"]);
  });

  it.each([[{}], [null], [{ state: "needed" }]])("takes %j for no setup at all, and draws the page", async (answer) => {
    const setup = new VoiceSetup({ json: vi.fn().mockResolvedValue(answer) } as unknown as EngineApi, { open: () => {}, close: () => {} });
    await setup.refresh();
    expect(setup.getView().status).toBeNull();
  });

  it("is drawn on a server too, where the ring has nothing to show yet", () => {
    const setup = new VoiceSetup({ json: vi.fn() } as unknown as EngineApi, { open: () => {}, close: () => {} });
    expect(renderToStaticMarkup(<VoiceSetupContext.Provider value={setup}><VoiceSetupRing /></VoiceSetupContext.Provider>)).toBe("");
  });

  it.each([["voice is here", ready()], ["the engine is older than this page", null]])("starts a talk when %s", async (_, first) => {
    const api = noTalk();
    const app = await open(first ?? status(), chat(api));
    if (!first) {
      app.engine.json.mockRejectedValue(new Error("404"));
      endWatch();
      roots.splice(0).forEach((root) => act(() => root.unmount()));
      const old = await open(status(), null);
      old.engine.away = true;
      const fresh = new VoiceSetup(old.engine as unknown as EngineApi, { open: () => {}, close: () => {} });
      await fresh.refresh();
      expect(fresh.getView().status).toBeNull();
      const root = createRoot(document.body.appendChild(document.createElement("div")));
      roots.push(root);
      await act(async () => root.render(<VoiceSetupContext.Provider value={fresh}>{chat(api)}</VoiceSetupContext.Provider>));
    }
    await press(app.button("Talk"));
    expect(api.json).toHaveBeenCalledWith("/sessions/s1/voice", expect.objectContaining({ method: "POST" }));
  });

  it("asks the engine on a computer that cannot run voice, and downloads nothing", async () => {
    const api = noTalk();
    const app = await open(status({ state: "unsupported" }), chat(api));
    await press(app.button("Talk"));
    expect(app.settings.open).toBe(false);
    expect(api.json).toHaveBeenCalledTimes(1); // it says no, or that another computer can by now (#904)
    expect(app.engine.calls).toEqual(["GET /voice/setup"]);
  });

  it("gives its place to Send while you type, as the microphone of a chat that is off does", () => {
    const microphone = { look: "setup" } as Parameters<typeof composerButtons>[2];
    expect(composerButtons(false, false, microphone)).toMatchObject({ mic: false, send: true });
    expect(composerButtons(true, false, microphone)).toMatchObject({ mic: true });
  });
});

describe("the ring at the top right", () => {
  it("is there only while voice comes onto the computer", async () => {
    expect((await open(needed())).ring()).toBeNull();
    expect((await open(ready())).ring()).toBeNull();
    expect((await open(status({ state: "unsupported" }))).ring()).toBeNull();
    expect((await open(status())).ring()?.getAttribute("aria-label")).toBe("Voice setup, 44 percent");
  });

  it("asks the engine every second while the setup runs, and stops with it", async () => {
    const app = await open(status());
    await after(3 * POLL_MS);
    expect(app.engine.calls).toHaveLength(4);
    app.engine.now = ready();
    await after(POLL_MS);
    await after(10 * POLL_MS);
    expect(app.engine.calls).toHaveLength(5);
  });

  it("lists the three parts, pauses and goes on", async () => {
    const app = await open(status());
    await press(app.ring());
    for (const line of ["Setting Up Voice", "About 4 min left", "1.0 of 2.5 GB", "0.8 of 2.0 GB", "0.4 of 0.5 GB", "2.2 of 5.0 GB"]) {
      expect(app.text()).toContain(line);
    }
    await press(app.button("Pause"));
    expect(app.text()).toContain("Setup Paused2.2 of 5.0 GB is kept");
    await press(app.button("Resume"));
    expect(app.text()).toContain("Setting Up Voice");
    expect(app.engine.calls).toEqual(["GET /voice/setup", "POST /voice/setup/pause", "POST /voice/setup/start"]);
  });

  it("says that voice is ready, waits for the person, and starts the talk in the open chat", async () => {
    const app = await open(status());
    const talk = vi.fn();
    app.setup.chat(talk);
    app.engine.now = ready();
    await after(POLL_MS);
    expect(app.text()).toContain("Voice Is Ready");
    await after(10 * CARD_MS);
    await press(app.button("Start Talking"));
    expect(talk).toHaveBeenCalledOnce();
    expect(app.ring()).toBeNull();
  });

  it("says where to press when no chat is open", async () => {
    const app = await open(status());
    app.engine.now = ready();
    await after(POLL_MS);
    expect(app.button("Start Talking")).toBeUndefined();
    expect(app.text()).toContain("Open a chat and press its microphone.");
  });

  it("shows for a moment where the setup went when Settings close, unless the pointer is on it", async () => {
    const app = await open(needed());
    await act(async () => { app.setup.open(); });
    await app.closeSettings();
    expect(app.text()).toContain("Setting Up Voice");
    await after(CARD_MS);
    expect(app.text()).not.toContain("Setting Up Voice");
    await act(async () => { app.setup.open(); });
    await app.closeSettings();
    const over = (type: string) => act(async () => {
      document.querySelector("[data-slot=popover-content]")?.dispatchEvent(new MouseEvent(type, { bubbles: true, relatedTarget: document.body }));
    });
    await over("pointerover");
    await after(3 * CARD_MS);
    expect(app.text()).toContain("Setting Up Voice");
    // It opens beside the X that closed Settings, so the pointer is on it for a blink: it still goes.
    await over("pointerout");
    await after(CARD_MS);
    expect(app.text()).not.toContain("Setting Up Voice");
  });

  it("does not close under the pointer: on the ring it stays, and reached while it goes it comes back", async () => {
    const app = await open(needed());
    await act(async () => { app.setup.open(); });
    await app.closeSettings();
    const pointer = (type: string) => act(async () => {
      app.ring()?.dispatchEvent(new MouseEvent(type, { bubbles: true, relatedTarget: document.body }));
    });
    await pointer("pointerover");
    await after(3 * CARD_MS);
    expect(app.text()).toContain("Setting Up Voice");
    await pointer("pointerout");
    await after(CARD_MS);
    expect(app.text()).not.toContain("Setting Up Voice");
    // The ring alone does not bring it back: that takes a press.
    await pointer("pointerover");
    expect(app.text()).not.toContain("Setting Up Voice");
    // It fades for a moment, and the pointer can still get to it then.
    await act(async () => { app.setup.hold(true); });
    expect(app.text()).toContain("Setting Up Voice");
    // Closed by the person, it stays closed.
    await act(async () => { app.setup.setCard(false); });
    await act(async () => { app.setup.hold(true); });
    expect(app.text()).not.toContain("Setting Up Voice");
  });

  it("stays when the person opened it", async () => {
    const app = await open(status());
    await press(app.ring());
    const box = document.querySelector("[data-slot=popover-content]");
    for (const type of ["pointerover", "pointerout"]) {
      await act(async () => { box?.dispatchEvent(new MouseEvent(type, { bubbles: true, relatedTarget: document.body })); });
    }
    await after(3 * CARD_MS);
    expect(app.text()).toContain("Setting Up Voice");
  });

  it("says that it starts while the first packages come, which nobody can count", async () => {
    const app = await open(status({ downloaded: 0, seconds_left: null }));
    expect(document.querySelector(".voice-ring[data-spins]")).toBeTruthy();
    await press(app.ring());
    expect(app.text()).toContain("Setting Up VoiceStarting");
    app.engine.now = status();
    await after(POLL_MS);
    expect(document.querySelector(".voice-ring[data-spins]")).toBeNull();
    expect(app.text()).toContain("Setting Up VoiceAbout 4 min left");
  });

  it("keeps its card behind Settings", async () => {
    const app = await open(status());
    await act(async () => { app.setup.settings(true); });
    app.engine.now = ready();
    await after(POLL_MS);
    expect(app.text()).not.toContain("Voice Is Ready");
    await act(async () => { app.setup.settings(false); });
    expect(app.text()).toContain("Voice Is Ready");
  });

  it("opens one card only, from the header that is on the screen", async () => {
    Object.assign(HTMLElement.prototype, { checkVisibility(this: HTMLElement) { return !this.closest("[hidden]"); } });
    const app = await open(status(), <><header hidden><VoiceSetupRing /></header><header><VoiceSetupRing /></header></>);
    await act(async () => { app.setup.setCard(true); });
    expect(document.querySelectorAll("[data-slot=popover-content]")).toHaveLength(1);
    Reflect.deleteProperty(HTMLElement.prototype, "checkVisibility");
  });

  it("keeps what it knows while the engine is away for a moment", async () => {
    const app = await open(status());
    app.engine.away = true;
    await after(2 * POLL_MS);
    expect(app.ring()).toBeTruthy();
    app.engine.away = false;
    app.engine.now = status({ downloaded: 3 * GB });
    await after(POLL_MS);
    expect(app.ring()?.getAttribute("aria-label")).toBe("Voice setup, 60 percent");
  });

  it("goes on asking after the internet dropped: the engine tries again by itself", async () => {
    const app = await open(status({ state: "error", problem: { kind: "internet", detail: "" } }));
    app.engine.now = status();
    await after(POLL_MS);
    expect(app.ring()?.getAttribute("aria-label")).toBe("Voice setup, 44 percent");
  });
});

describe("the setup page", () => {
  const page = (close = () => {}) => <VoiceSetupPage onClose={close} />;
  const play = () => vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue();
  beforeEach(() => { vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => undefined); });

  it("asks before the first download when somebody opens it from Settings", async () => {
    const app = await open(needed(), page());
    expect(app.text()).toContain("Set Up VoiceTalk to your agents instead of typing.");
    expect(app.text()).toContain("5 GB download, one time");
    expect(app.engine.calls).toEqual(["GET /voice/setup"]);
    await press(app.button("Set Up Voice"));
    expect(app.engine.calls.at(-1)).toBe("POST /voice/setup/start");
    expect(app.text()).toContain("Kollab is downloading voice, 5 GB, only this once.");
  });

  it("plays each voice from a file that came with Kollab, and saves the one you press", async () => {
    const plays = play();
    const app = await open(status(), page());
    const names = [...document.querySelectorAll("[aria-label='Agent Voice'] button")].map((one) => one.textContent);
    expect(names).toEqual(["Carter", "Davis", "Emma", "Frank", "Grace", "Mike", "Samuel"]);
    expect(app.button("Carter")?.getAttribute("aria-pressed")).toBe("true");
    await press(app.button("Emma"));
    expect(plays).toHaveBeenCalledOnce();
    expect(document.querySelector("audio")?.src).toMatch(/emma/);
    expect(app.text()).toContain("This is how I sound. What are we building today?");
    expect(app.button("Emma")?.getAttribute("aria-pressed")).toBe("true");
    expect(app.engine.calls).toContain('POST /voice/setup/voice {"voice":"Emma"}');
    await act(async () => { document.querySelector("audio")?.dispatchEvent(new Event("ended")); });
    expect(app.text()).toContain("Press a name to hear it.");
  });

  it("says when a sample cannot play, and still saves the voice", async () => {
    vi.spyOn(HTMLMediaElement.prototype, "play").mockRejectedValue(new Error("no sound"));
    const app = await open(status(), page());
    await press(app.button("Mike"));
    expect(app.text()).toContain("This sample cannot play here.");
    expect(app.button("Mike")?.getAttribute("aria-pressed")).toBe("true");
  });

  it("leaves the voices out when another speech engine is picked", async () => {
    const app = await open(status({ voice: null }), page());
    expect(app.text()).not.toContain("Pick a Voice");
    expect(app.text()).toContain("How It Works");
  });

  it("tightens the setup page at tablet width so the explanation clears the download footer", async () => {
    await open(status(), page());
    const content = [...document.querySelectorAll("div")].find((one) =>
      one.classList.contains("overflow-y-auto") && [...one.querySelectorAll("h4")].some((heading) => heading.textContent === "How It Works"),
    );
    expect(content).toBeTruthy();
    expect(content?.classList.contains("max-lg:gap-4")).toBe(true);
    expect(content?.querySelector(".grid")?.classList.contains("max-lg:gap-y-4")).toBe(true);
    expect(content?.querySelector("h4")?.parentElement?.classList.contains("max-lg:gap-3")).toBe(true);
  });

  it("stays until it is closed when voice gets ready on it, and starts the talk", async () => {
    const app = await open(status(), <>{page()}<VoiceSetupRing /></>);
    const talk = vi.fn();
    app.setup.chat(talk);
    expect(app.text()).toContain("Downloading2.2 of 5.0 GBAbout 4 min left");
    app.engine.now = status({ downloaded: 5 * GB, seconds_left: 0 });
    await after(POLL_MS);
    expect(app.text()).toContain("Everything is here. Kollab gets it ready now.");
    app.engine.now = ready();
    await after(POLL_MS);
    expect(app.text()).toContain("Voice Is ReadyPress Start Talking. That is all.");
    expect(document.querySelector("[data-slot=popover-content]")).toBeNull();
    await press(app.button("Start Talking"));
    expect(talk).toHaveBeenCalledOnce();
    expect(app.setup.getView()).toMatchObject({ page: false, card: false, fresh: false });
  });

  it("says a pause once, and goes on", async () => {
    const app = await open(status({ state: "paused" }), page());
    expect(app.text()).toContain("Set Up VoiceThe download is paused.");
    expect(app.text()).not.toContain("Setup Paused");
    expect(app.text()).toContain("2.2 of 5.0 GB is kept");
    await press(app.button("Resume"));
    expect(app.engine.calls.at(-1)).toBe("POST /voice/setup/start");
  });

  it("closes, and helps when something stopped it", async () => {
    const close = vi.fn();
    const app = await open(status({ state: "error", problem: { kind: "space", detail: "", needed: 6.4 * GB, free: 3.9 * GB } }), page(close));
    expect(app.text()).toContain("Not Enough Space. 7 GB needed, 3 GB free");
    await press(app.button("Close"));
    expect(close).toHaveBeenCalledOnce();
    await press(app.button("Check Again"));
    expect(app.engine.calls.at(-1)).toBe("POST /voice/setup/start");
  });
});

describe("the words", () => {
  it.each([
    [status({ seconds_left: null }), ""],
    [status({ downloaded: 0, seconds_left: null }), "Starting"],
    [status({ seconds_left: 5 }), "About 1 min left"],
    [status({ seconds_left: 61 }), "About 2 min left"],
    [status({ downloaded: 5 * GB }), "Almost ready"],
    [status({ state: "paused" }), ""],
  ])("time left %#", (now, line) => expect(timeLeft(now)).toBe(line));

  const problem = (kind: string, detail = "") => status({ state: "error", problem: { kind, detail, needed: 6.4 * GB, free: 3.9 * GB } as never });
  it.each([
    [status(), null],
    [status({ state: "paused" }), { title: "Setup Paused", line: "2.2 of 5.0 GB is kept", button: "Resume" }],
    [problem("internet"), { title: "Internet Dropped", line: "2.2 of 5.0 GB is kept", button: "Try Again" }],
    [problem("space"), { title: "Not Enough Space", line: "7 GB needed, 3 GB free", button: "Check Again" }],
    [problem("memory"), { title: "Not Enough Memory", line: "Close some apps, then try again.", button: "Try Again" }],
    [problem("other", "The file changed (404)."), { title: "Setup Stopped", line: "The file changed (404).", button: "Try Again" }],
  ])("what stopped it %#", (now, said) => expect(trouble(now)).toEqual(said));

  it("names a small rest in tenths", () => {
    expect([5.03 * GB, 0.142 * GB].map(roughly)).toEqual(["5 GB", "0.1 GB"]);
  });
});
