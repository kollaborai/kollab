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
let sessionOpen: boolean;
let onSessionOpenChange: ReturnType<typeof vi.fn>;

function renderHandles() {
  root.render(<MobileDrawerHandles sessionOpen={sessionOpen} onSessionOpenChange={onSessionOpenChange} />);
}

function pointer(type: string, x: number, y = 100, pointerId = 1) {
  const event = new MouseEvent(type, { bubbles: true, cancelable: true, clientX: x, clientY: y });
  Object.defineProperties(event, { pointerId: { value: pointerId }, isPrimary: { value: true } });
  return event as PointerEvent;
}

function click(detail = 1) {
  return new MouseEvent("click", { bubbles: true, cancelable: true, detail });
}

beforeEach(() => {
  vi.useFakeTimers();
  sidebar.openMobile = false;
  sidebar.setOpenMobile.mockReset();
  sessionOpen = false;
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
  onSessionOpenChange = vi.fn((open: boolean) => {
    sessionOpen = open;
    renderHandles();
  });
  sidebar.setOpenMobile.mockImplementation((open: boolean) => {
    sidebar.openMobile = open;
    renderHandles();
  });
  act(renderHandles);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
  document.querySelectorAll("[data-test-drawer]").forEach((el) => el.remove());
  vi.useRealTimers();
});

it("uses the distance threshold, drag slop, and cancellation when deciding to open", () => {
  expect(drawerShouldOpen(0, 288)).toBe(false);
  expect(drawerShouldOpen(30, 288)).toBe(false);
  expect(drawerShouldOpen(72, 288)).toBe(true);
  expect(drawerShouldOpen(200, 288, true)).toBe(false);
  expect(drawerShouldOpen(0, 288, false, 30)).toBe(false);
});

describe.each([
  { label: "Agents", side: "left", start: 20, finish: 120, selector: '[data-sidebar="sidebar"][data-mobile="true"]' },
  { label: "Session", side: "right", start: 370, finish: 270, selector: "[data-session-controls-sheet]" },
] as const)("$side drawer handle", ({ label, side, start, finish, selector }) => {
  const openDrawer = () => side === "left" ? sidebar.setOpenMobile : onSessionOpenChange;

  function drawer() {
    const el = document.createElement("div");
    el.dataset.testDrawer = "true";
    if (side === "left") { el.dataset.sidebar = "sidebar"; el.dataset.mobile = "true"; }
    else el.dataset.sessionControlsSheet = "";
    el.getBoundingClientRect = () => ({ width: 288 } as DOMRect);
    document.body.appendChild(el);
    return el;
  }

  function handle() {
    return host.querySelector<HTMLButtonElement>(`[aria-label="Open ${label}"]`)!;
  }

  function begin() {
    act(() => handle().dispatchEvent(pointer("pointerdown", start)));
  }

  it("opens on a tap only after the visible handle is clicked", () => {
    const button = handle();
    const path = button.querySelector("path")!;
    expect(button.className).toContain("pointer-events-none");
    expect(path.className.baseVal).toContain("pointer-events-auto");

    begin();
    expect(openDrawer()).not.toHaveBeenCalled();
    act(() => window.dispatchEvent(pointer("pointerup", start)));
    expect(openDrawer()).not.toHaveBeenCalled();
    act(() => button.dispatchEvent(click()));
    expect(openDrawer()).toHaveBeenCalledWith(true);
  });

  it("opens on a directional horizontal pull and suppresses the repeated entry animation", () => {
    const sheet = drawer();
    expect(document.querySelector(selector)).toBe(sheet);
    begin();
    expect(openDrawer()).not.toHaveBeenCalled();
    act(() => window.dispatchEvent(pointer("pointermove", finish)));
    expect(openDrawer()).toHaveBeenCalledWith(true);
    expect(document.documentElement.style.getPropertyValue("--kollab-drawer-distance")).toBe("100px");
    act(() => window.dispatchEvent(pointer("pointerup", finish)));
    expect(document.documentElement.dataset.kollabDrawerDrag).toBe(`${side}-open`);
    expect(sheet.dataset.kollabDrawerHandled).toBe("true");
    act(() => vi.advanceTimersByTime(220));
    expect(document.documentElement.dataset.kollabDrawerDrag).toBeUndefined();
    expect(sheet.getAttribute("data-kollab-drawer-handled")).toBe("true");
    expect(openDrawer()).not.toHaveBeenCalledWith(false);
  });

  it("does not open or prevent a vertical scroll", () => {
    begin();
    const move = pointer("pointermove", start, 124);
    act(() => window.dispatchEvent(move));
    expect(openDrawer()).not.toHaveBeenCalled();
    expect(move.defaultPrevented).toBe(false);
    expect(document.documentElement.dataset.kollabDrawerDrag).toBeUndefined();
    act(() => window.dispatchEvent(pointer("pointerup", start, 124)));
  });

  it("ignores other pointers and rejects a pull toward the opposite edge", () => {
    begin();
    act(() => window.dispatchEvent(pointer("pointermove", finish, 100, 2)));
    expect(openDrawer()).not.toHaveBeenCalled();
    const opposite = side === "left" ? start - 40 : start + 40;
    const move = pointer("pointermove", opposite);
    act(() => window.dispatchEvent(move));
    expect(openDrawer()).not.toHaveBeenCalled();
    expect(move.defaultPrevented).toBe(false);
    expect(document.documentElement.dataset.kollabDrawerDrag).toBeUndefined();
  });

  it("returns a short horizontal pull to the edge", () => {
    drawer();
    begin();
    const short = side === "left" ? start + 20 : start - 20;
    act(() => window.dispatchEvent(pointer("pointermove", short)));
    expect(openDrawer()).toHaveBeenCalledWith(true);
    act(() => window.dispatchEvent(pointer("pointerup", short)));
    expect(document.documentElement.dataset.kollabDrawerDrag).toBe(`${side}-closed`);
    act(() => vi.advanceTimersByTime(220));
    expect(openDrawer()).toHaveBeenLastCalledWith(false);
  });

  it("closes after a cancelled pull", () => {
    drawer();
    begin();
    act(() => window.dispatchEvent(pointer("pointermove", finish)));
    act(() => window.dispatchEvent(pointer("pointercancel", finish)));
    expect(document.documentElement.dataset.kollabDrawerDrag).toBe(`${side}-closed`);
    act(() => vi.advanceTimersByTime(220));
    expect(openDrawer()).toHaveBeenLastCalledWith(false);
  });

  it("cancels its close timer when the header closes and reopens the drawer", () => {
    drawer();
    begin();
    act(() => window.dispatchEvent(pointer("pointermove", finish)));
    act(() => window.dispatchEvent(pointer("pointerup", finish)));

    act(() => openDrawer()(false));
    act(() => openDrawer()(true));
    act(() => vi.advanceTimersByTime(220));

    expect(openDrawer().mock.calls.filter(([open]) => open === false)).toHaveLength(1);
    expect(openDrawer()).toHaveBeenLastCalledWith(true);
    expect(document.documentElement.dataset.kollabDrawerDrag).toBeUndefined();
  });

  it("cancels an active pull when the header closes and reopens before pointer release", () => {
    drawer();
    begin();
    const short = side === "left" ? start + 20 : start - 20;
    act(() => window.dispatchEvent(pointer("pointermove", short)));
    expect(openDrawer()).toHaveBeenCalledWith(true);

    act(() => openDrawer()(false));
    act(() => openDrawer()(true));
    act(() => window.dispatchEvent(pointer("pointerup", short)));
    act(() => vi.advanceTimersByTime(220));

    expect(openDrawer().mock.calls.filter(([open]) => open === false)).toHaveLength(1);
    expect(openDrawer()).toHaveBeenLastCalledWith(true);
    expect(document.documentElement.dataset.kollabDrawerDrag).toBeUndefined();
  });
});

it("clears each drawer animation marker after its panel closes", () => {
  const left = document.createElement("div");
  left.dataset.testDrawer = "true";
  left.dataset.sidebar = "sidebar";
  left.dataset.mobile = "true";
  const right = document.createElement("div");
  right.dataset.testDrawer = "true";
  right.dataset.sessionControlsSheet = "";
  document.body.append(left, right);

  act(() => {
    sidebar.openMobile = true;
    sessionOpen = true;
    renderHandles();
  });
  left.dataset.kollabDrawerHandled = "true";
  right.dataset.kollabDrawerHandled = "true";

  act(() => {
    sidebar.openMobile = false;
    sessionOpen = false;
    renderHandles();
  });
  expect(left.hasAttribute("data-kollab-drawer-handled")).toBe(false);
  expect(right.hasAttribute("data-kollab-drawer-handled")).toBe(false);
});
