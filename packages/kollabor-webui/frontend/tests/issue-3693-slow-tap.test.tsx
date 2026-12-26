// @vitest-environment jsdom
// A finger that rests on an agent and does not move is a tap: the agent's chat opens (#3693).
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { AgentSidebarList, AgentSidebarRow } from "@/components/shell/AgentSidebarRow";
import { relayDetachedTouches } from "@/components/shell/touch-relay";
import { SidebarProvider } from "@/components/ui/sidebar";

const opened = vi.fn();
const reordered = vi.fn();
let unmount = () => {};

beforeEach(async () => {
  vi.useFakeTimers();
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.stubGlobal("matchMedia", () => ({ matches: false, addEventListener() {}, removeEventListener() {} }));
  document.body.innerHTML = "<div></div>";
  const root = createRoot(document.body.firstElementChild!);
  const row = (name: string, index: number) => (
    <AgentSidebarRow key={name} name={name} drag={{ id: name, index }} onHide={() => {}}>
      <button onClick={() => opened(name)}>{name}</button>
    </AgentSidebarRow>
  );
  await act(async () => root.render(
    <SidebarProvider>
      <AgentSidebarList id="agents" beginDrag={() => () => {}} onReorder={reordered}>{[row("lapis", 0), row("onyx", 1)]}</AgentSidebarList>
    </SidebarProvider>,
  ));
  const stopRelay = relayDetachedTouches(window);
  unmount = () => { act(() => root.unmount()); stopRelay(); };
});

afterEach(() => {
  unmount();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

const button = (name: string) => [...document.querySelectorAll("button")].find((el) => el.textContent === name)!;

/** What a touch screen sends: everything goes to the first target, also when it has left the page. A click follows only when nobody stopped the end of the touch. */
async function touch(name: string, ms: number, moves: number[] = []) {
  const target = button(name);
  const send = (type: string, x: number) => {
    const at = [{ clientX: x, clientY: 20, force: 0 }];
    const event = Object.assign(new Event(type, { bubbles: true, cancelable: true }), { touches: type === "touchend" ? [] : at, changedTouches: at });
    act(() => { target.dispatchEvent(event); });
    return event;
  };
  let x = 20;
  send("touchstart", x);
  await act(async () => { await vi.advanceTimersByTimeAsync(ms); });
  for (const by of moves) send("touchmove", (x += by));
  const end = send("touchend", x);
  if (!end.defaultPrevented && target.isConnected) act(() => target.click());
  await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
}

it.each([60, 150, 400, 2000])("opens the chat after a touch of %i ms", async (ms) => {
  await touch("onyx", ms);
  expect(opened.mock.calls).toEqual([["onyx"]]);
  expect(reordered).not.toHaveBeenCalled();
});

it("opens the chat when the finger trembles", async () => {
  await touch("lapis", 200, [2, -3]);
  expect(opened.mock.calls).toEqual([["lapis"]]);
});

it("does not open the chat when the finger drags the row, also back to its place", async () => {
  await touch("lapis", 200, [30, -30]);
  expect(opened).not.toHaveBeenCalled();
});

it("stages a real phone chat before the held-touch browser proof", () => {
  const proof = readFileSync(resolve(process.cwd(), "tests/phonelink-store-slow-tap-3693-browser-proof.mjs"), "utf8");

  expect(proof).toContain("makeFixtures");
  expect(proof).toContain("openVite");
  expect(proof).toContain("openPage");
  expect(proof).toContain('Input.dispatchTouchEvent');
  expect(proof).toContain("slow-tap-target");
  expect(proof).toContain("This chat opened from a held touch.");
  expect(proof).toContain("3693-held-touch-chat-390.png");
});
