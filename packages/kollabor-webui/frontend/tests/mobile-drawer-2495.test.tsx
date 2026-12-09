// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const sidebar = vi.hoisted(() => ({ isMobile: true, openMobile: false, setOpenMobile: vi.fn() }));
vi.mock("@/components/ui/sidebar", () => ({ useSidebar: () => sidebar }));
import { drawerShouldOpen, MobileDrawerHandles } from "@/components/shell/MobileDrawerHandles";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
let host: HTMLDivElement;
let root: Root;
let onSessionOpenChange: ReturnType<typeof vi.fn>;

function pointer(type: string, x: number, y = 100) {
  const event = new MouseEvent(type, { bubbles: true, cancelable: true, clientX: x, clientY: y });
  Object.defineProperties(event, { pointerId: { value: 1 }, isPrimary: { value: true } });
  return event;
}

beforeEach(() => {
  vi.useFakeTimers();
  sidebar.setOpenMobile.mockReset();
  onSessionOpenChange = vi.fn();
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
  act(() => root.render(<MobileDrawerHandles sessionOpen={false} onSessionOpenChange={onSessionOpenChange} />));
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
  document.querySelectorAll("[data-test-drawer]").forEach((el) => el.remove());
  vi.useRealTimers();
});

it("clears the animation marker after either drawer closes", () => {
  const left = document.createElement("div");
  left.dataset.testDrawer = "true";
  left.dataset.sidebar = "sidebar";
  left.dataset.mobile = "true";
  const right = document.createElement("div");
  right.dataset.testDrawer = "true";
  right.dataset.sessionControlsSheet = "";
  document.body.append(left, right);

  sidebar.openMobile = true;
  act(() => root.render(<MobileDrawerHandles sessionOpen={true} onSessionOpenChange={onSessionOpenChange} />));
  left.dataset.kollabDrawerHandled = "true";
  right.dataset.kollabDrawerHandled = "true";

  sidebar.openMobile = false;
  act(() => root.render(<MobileDrawerHandles sessionOpen={false} onSessionOpenChange={onSessionOpenChange} />));
  expect(left.hasAttribute("data-kollab-drawer-handled")).toBe(false);
  expect(right.hasAttribute("data-kollab-drawer-handled")).toBe(false);
});

it("uses the threshold, cancellation, and total travel when deciding to open", () => {
  expect(drawerShouldOpen(0, 288)).toBe(true);
  expect(drawerShouldOpen(30, 288)).toBe(false);
  expect(drawerShouldOpen(72, 288)).toBe(true);
  expect(drawerShouldOpen(200, 288, true)).toBe(false);
  expect(drawerShouldOpen(0, 288, false, 30)).toBe(false);
});

describe.each([
  { label: "Agents", side: "left", start: 20, finish: 120, selector: '[data-sidebar="sidebar"][data-mobile="true"]' },
  { label: "Session", side: "right", start: 370, finish: 270, selector: "[data-session-controls-sheet]" },
] as const)("$side drawer handle", ({ label, side, start, finish, selector }) => {
  function drawer() {
    const el = document.createElement("div");
    el.dataset.testDrawer = "true";
    if (side === "left") { el.dataset.sidebar = "sidebar"; el.dataset.mobile = "true"; }
    else el.dataset.sessionControlsSheet = "";
    el.getBoundingClientRect = () => ({ width: 288 } as DOMRect);
    document.body.appendChild(el);
    return el;
  }
  function begin() {
    const handle = host.querySelector<HTMLButtonElement>(`[aria-label="Open ${label}"]`)!;
    act(() => handle.dispatchEvent(pointer("pointerdown", start)));
    expect(side === "left" ? sidebar.setOpenMobile : onSessionOpenChange).toHaveBeenCalledWith(true);
    return handle;
  }

  it("opens on a pull and keeps the entry animation suppressed after settling", () => {
    const sheet = drawer();
    expect(document.querySelector(selector)).toBe(sheet);
    begin();
    act(() => window.dispatchEvent(pointer("pointermove", finish)));
    expect(document.documentElement.style.getPropertyValue("--kollab-drawer-distance")).toBe("100px");
    act(() => window.dispatchEvent(pointer("pointerup", finish)));
    expect(document.documentElement.dataset.kollabDrawerDrag).toBe(`${side}-open`);
    expect(sheet.dataset.kollabDrawerHandled).toBe("true");
    act(() => vi.advanceTimersByTime(220));
    expect(document.documentElement.dataset.kollabDrawerDrag).toBeUndefined();
    expect(document.querySelector(selector)?.getAttribute("data-kollab-drawer-handled")).toBe("true");
    expect(side === "left" ? sidebar.setOpenMobile : onSessionOpenChange).not.toHaveBeenCalledWith(false);
  });

  it("opens on a tap and returns a short pull to the edge", () => {
    drawer();
    begin();
    act(() => window.dispatchEvent(pointer("pointerup", start)));
    expect(document.documentElement.dataset.kollabDrawerDrag).toBe(`${side}-open`);
    act(() => vi.advanceTimersByTime(220));
    begin();
    const short = side === "left" ? start + 20 : start - 20;
    act(() => window.dispatchEvent(pointer("pointermove", short)));
    act(() => window.dispatchEvent(pointer("pointerup", short)));
    expect(document.documentElement.dataset.kollabDrawerDrag).toBe(`${side}-closed`);
    act(() => vi.advanceTimersByTime(220));
    expect(side === "left" ? sidebar.setOpenMobile : onSessionOpenChange).toHaveBeenLastCalledWith(false);
  });

  it("closes after a cancelled pull", () => {
    drawer();
    begin();
    act(() => window.dispatchEvent(pointer("pointermove", finish)));
    act(() => window.dispatchEvent(pointer("pointercancel", finish)));
    expect(document.documentElement.dataset.kollabDrawerDrag).toBe(`${side}-closed`);
    act(() => vi.advanceTimersByTime(220));
    expect(side === "left" ? sidebar.setOpenMobile : onSessionOpenChange).toHaveBeenLastCalledWith(false);
  });
});
