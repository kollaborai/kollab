// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { Dictate, MOST_MS } from "./dictate";
import { VoiceSetupContext } from "./setup-ring";
import { NO_SETUP, type VoiceSetup } from "./voice-setup";

const mic = vi.hoisted(() => ({ hear: null as null | ((sound: Uint8Array<ArrayBuffer>) => void), fails: null as unknown, stops: 0 }));
vi.mock("./listen", () => ({
  listen: async (onSound: (sound: Uint8Array<ArrayBuffer>) => void) => {
    if (mic.fails) throw mic.fails;
    mic.hear = onSound;
    return { level: () => 0, stop: () => { mic.stops += 1; } };
  },
}));

let root: Root;
let box: HTMLElement;
const said = vi.fn();
const busy = vi.fn();
const request = vi.fn();
const setup = { open: vi.fn(), subscribe: () => () => undefined, getView: () => NO_SETUP } as unknown as VoiceSetup;
const button = (name: RegExp) => [...box.querySelectorAll("button")].find((each) => name.test(each.getAttribute("aria-label") ?? each.textContent ?? ""));
const press = (name: RegExp) => act(async () => button(name)!.click());
const answer = (body: unknown) => Promise.resolve(new Response(JSON.stringify(body)));
/** What the engine says to a recording. To the press before it, it says that the speech model loads. */
let recording: () => Promise<Response>;
let loads: () => Promise<Response>;
const answers = (body: unknown) => { recording = () => answer(body); };
const sent = () => request.mock.calls.filter(([, init]) => (init as RequestInit).body) as [string, RequestInit][];

beforeEach(async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  Object.assign(mic, { hear: null, fails: null, stops: 0 });
  vi.clearAllMocks();
  recording = () => answer({ text: "" });
  loads = () => answer({ text: "" });
  request.mockReset().mockImplementation((_: string, init: RequestInit) => (init.body ? recording() : loads()));
  box = document.body.appendChild(document.createElement("div"));
  root = createRoot(box);
  await act(async () => root.render(
    <VoiceSetupContext.Provider value={setup}><Dictate request={request} field="Notes" onText={said} onBusy={busy} /></VoiceSetupContext.Provider>,
  ));
});
afterEach(async () => {
  await act(async () => root.unmount());
  box.remove();
  vi.useRealTimers();
});

it("gives the words to the field and closes the microphone", async () => {
  await press(/^Talk instead of typing: Notes$/);
  expect(box.textContent).toContain("Listening");
  mic.hear!(new Uint8Array([1, 2]));
  mic.hear!(new Uint8Array([3, 4]));
  answers({ text: "List my chapters." });
  expect(busy.mock.calls).toEqual([[true]]);
  await press(/^Done Talking$/);
  expect(busy.mock.calls).toEqual([[true], [false]]);
  expect(mic.stops).toBe(1);
  const [[path, init]] = sent();
  expect([path, init.method, (init.body as Blob).size]).toEqual(["/voice/dictation", "POST", 4]);
  expect(said.mock.calls).toEqual([["List my chapters."]]);
  expect(button(/^Talk/)).toBeTruthy();
});

it("sends nothing after Cancel, and drops an answer for a field that is gone", async () => {
  await press(/^Talk/);
  mic.hear!(new Uint8Array([1, 2]));
  await press(/^Cancel$/);
  expect([mic.stops, sent().length]).toEqual([1, 0]);
  await press(/^Talk/);
  mic.hear!(new Uint8Array([1, 2]));
  let late = (_: Response) => {};
  recording = () => new Promise<Response>((done) => { late = done; });
  await press(/^Done Talking$/);
  await act(async () => root.render(null));
  await act(async () => late(new Response(JSON.stringify({ text: "Late." }))));
  expect(said).not.toHaveBeenCalled();
});

it("stops by itself after a minute", async () => {
  vi.useFakeTimers();
  await press(/^Talk/);
  mic.hear!(new Uint8Array([1, 2]));
  answers({ text: "A long one." });
  await act(async () => { await vi.advanceTimersByTimeAsync(MOST_MS); });
  expect(said.mock.calls).toEqual([["A long one."]]);
});

it("says what went wrong, with the button that helps", async () => {
  await press(/^Talk/);
  await press(/^Done Talking$/);
  expect(box.textContent).toContain("Kollab heard no words.");
  recording = () => Promise.reject(new Error("503: Voice does not answer."));
  await press(/^Talk/);
  mic.hear!(new Uint8Array([1, 2]));
  await press(/^Done Talking$/);
  expect(box.textContent).toContain("Voice does not answer.");
  loads = () => Promise.reject(new Error("409: Voice is not set up on Desk yet."));
  await press(/^Talk/);
  expect(mic.stops, "the microphone closes at once").toBe(3);
  expect(box.querySelector("[role=alert]")!.textContent).toBe("Voice is not set up on Desk yet.Set Up Voice");
  await press(/^Set Up Voice$/);
  expect(setup.open).toHaveBeenCalledOnce();
  mic.fails = new DOMException("no", "NotAllowedError");
  await press(/^Talk/);
  expect(box.textContent).toContain("The microphone is blocked.");
  expect(button(/^Allow Microphone$/)).toBeTruthy();
});
