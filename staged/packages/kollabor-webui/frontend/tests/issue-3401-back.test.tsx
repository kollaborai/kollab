// @vitest-environment jsdom
// The Android back button closes what is open on the page, one layer for each press (#3401).
import { act, useEffect, useState } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { answerBackButton } from "@/phonelink/android-back";
import { BiometricLockScreen } from "@/phonelink/BiometricLock";

let root: Root;
let stop: () => void;
const leaveView = vi.fn(() => false);

/** One press. True: the page did something. False: the app goes to the background. */
async function press() {
  let answer: boolean | undefined;
  await act(async () => { answer = window.__KOLLAB_BACK__?.(); });
  return answer;
}

const layers = () => [...document.querySelectorAll('[role="dialog"][data-state="open"], [role="menu"][data-state="open"]')].map((layer) => layer.getAttribute("role"));

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  // jsdom has no layout, so everything counts as visible.
  vi.spyOn(Element.prototype, "getClientRects").mockReturnValue([{}] as unknown as DOMRectList);
  document.body.innerHTML = '<div id="root"></div>';
  root = createRoot(document.getElementById("root")!);
  leaveView.mockReset().mockReturnValue(false);
  stop = answerBackButton(leaveView);
});

afterEach(async () => {
  await act(async () => root.unmount());
  stop();
  document.body.innerHTML = "";
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function Settings({ onUp }: { onUp?: () => void }) {
  const [open, setOpen] = useState(true);
  const [menu, setMenu] = useState(false);
  // A person opens the menu after its dialog is on the page, never in the same commit.
  useEffect(() => {
    if (!onUp) requestAnimationFrame(() => setMenu(true));
  }, [onUp]);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent aria-describedby={undefined}>
        <DialogTitle>Settings</DialogTitle>
        {onUp ? <button type="button" aria-label="Back to settings areas" onClick={onUp} /> : null}
        <DropdownMenu open={menu} onOpenChange={setMenu}>
          <DropdownMenuTrigger>More</DropdownMenuTrigger>
          <DropdownMenuContent><DropdownMenuItem>Rename</DropdownMenuItem></DropdownMenuContent>
        </DropdownMenu>
      </DialogContent>
    </Dialog>
  );
}

async function show(node: React.ReactNode) {
  await act(async () => root.render(node));
  await act(async () => new Promise((done) => requestAnimationFrame(done)));
}

it("closes the top layer, then the one below, then asks the view", async () => {
  await show(<Settings />);
  expect(layers()).toEqual(["dialog", "menu"]);

  expect(await press()).toBe(true);
  expect(layers()).toEqual(["dialog"]);
  expect(await press()).toBe(true);
  expect(layers()).toEqual([]);
  expect(leaveView).not.toHaveBeenCalled();

  expect(await press()).toBe(false);
  leaveView.mockReturnValue(true);
  expect(await press()).toBe(true);
});

it("goes one step up inside a panel before it closes the panel", async () => {
  const up = vi.fn();
  await act(async () => root.render(<Settings onUp={up} />));
  expect(await press()).toBe(true);
  expect(up).toHaveBeenCalledOnce();
  expect(layers()).toEqual(["dialog"]);
});

it("sends no key when nothing is open, because Escape in the message box stops the agent", async () => {
  const keys = vi.fn();
  document.addEventListener("keydown", keys);
  await act(async () => root.render(<textarea aria-label="Message input" />));
  document.querySelector("textarea")!.focus();
  expect(await press()).toBe(false);
  document.removeEventListener("keydown", keys);
  expect(keys).not.toHaveBeenCalled();
});

it("closes a dialog that listens for Escape by itself, and skips one that is hidden", async () => {
  const close = vi.fn();
  await act(async () => root.render(<div role="dialog" onKeyDown={(event) => event.key === "Escape" && close()} />));
  expect(await press()).toBe(true);
  expect(close).toHaveBeenCalledOnce();

  // The code editor keeps its find bar on the page after it closes.
  await act(async () => root.render(<div role="dialog" aria-hidden="true" onKeyDown={close} />));
  expect(await press()).toBe(false);
  expect(close).toHaveBeenCalledOnce();
});

it("never opens a locked app or changes what is under the lock screen", async () => {
  const unlock = vi.fn();
  await show(<><Settings /><BiometricLockScreen onUnlock={unlock} /></>);
  leaveView.mockReturnValue(true);
  expect(await press()).toBe(false);
  expect(layers()).toEqual(["dialog", "menu"]);
  expect(leaveView).not.toHaveBeenCalled();
  expect(unlock).not.toHaveBeenCalled();
});
