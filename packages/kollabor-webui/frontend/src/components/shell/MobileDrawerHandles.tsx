import { useEffect, useRef, type PointerEvent as ReactPointerEvent } from "react";
import { useSidebar } from "@/components/ui/sidebar";

type Side = "left" | "right";
const DRAG_SLOP = 8;
const SETTLE_MS = 220;

/** A horizontal pull opens the drawer; a short pull returns it to the edge. */
export function drawerShouldOpen(distance: number, width: number, cancelled = false, travel = distance): boolean {
  return !cancelled && travel >= DRAG_SLOP && distance >= Math.max(44, width * 0.25);
}

export function MobileDrawerHandles({ sessionOpen, onSessionOpenChange }: {
  sessionOpen: boolean;
  onSessionOpenChange: (open: boolean) => void;
}) {
  const { isMobile, openMobile, setOpenMobile } = useSidebar();
  const cleanup = useRef<(() => void) | null>(null);
  const settleTimer = useRef<number | null>(null);
  const ignoreGestureOpenState = useRef<string | null>(null);
  const observedPanelState = useRef(`${openMobile}:${sessionOpen}`);
  const suppressClick = useRef(false);
  useEffect(() => () => cleanup.current?.(), []);
  useEffect(() => {
    const state = `${openMobile}:${sessionOpen}`;
    if (state === observedPanelState.current) return;
    observedPanelState.current = state;
    if (state === ignoreGestureOpenState.current) {
      ignoreGestureOpenState.current = null;
      return;
    }
    ignoreGestureOpenState.current = null;
    cleanup.current?.();
  }, [openMobile, sessionOpen]);
  useEffect(() => {
    if (!openMobile) document.querySelector<HTMLElement>('[data-sidebar="sidebar"][data-mobile="true"]')
      ?.removeAttribute("data-kollab-drawer-handled");
  }, [openMobile]);
  useEffect(() => {
    if (!sessionOpen) document.querySelector<HTMLElement>("[data-session-controls-sheet]")
      ?.removeAttribute("data-kollab-drawer-handled");
  }, [sessionOpen]);
  // A tapped notification shows its chat, with no drawer over it (#3536).
  useEffect(() => {
    const close = () => { setOpenMobile(false); onSessionOpenChange(false); };
    window.addEventListener("kollab:close-drawers", close);
    return () => window.removeEventListener("kollab:close-drawers", close);
  }, [onSessionOpenChange, setOpenMobile]);
  if (!isMobile) return null;

  const start = (event: ReactPointerEvent<HTMLButtonElement>, side: Side) => {
    if (!event.isPrimary || openMobile || sessionOpen) return;
    cleanup.current?.();
    suppressClick.current = false;
    const root = document.documentElement;
    const pointerId = event.pointerId;
    const startX = event.clientX;
    const startY = event.clientY;
    let distance = 0;
    let travel = 0;
    let dragging = false;
    const close = () => side === "left" ? setOpenMobile(false) : onSessionOpenChange(false);
    const target = () => document.querySelector<HTMLElement>(side === "left"
      ? '[data-sidebar="sidebar"][data-mobile="true"]'
      : "[data-session-controls-sheet]");
    const reset = () => {
      window.removeEventListener("pointermove", move, true);
      window.removeEventListener("pointerup", up, true);
      window.removeEventListener("pointercancel", cancel, true);
      if (settleTimer.current !== null) {
        window.clearTimeout(settleTimer.current);
        settleTimer.current = null;
      }
      delete root.dataset.kollabDrawerDrag;
      root.style.removeProperty("--kollab-drawer-distance");
      cleanup.current = null;
    };
    const move = (next: PointerEvent) => {
      if (next.pointerId !== pointerId) return;
      const horizontal = side === "left" ? next.clientX - startX : startX - next.clientX;
      const vertical = next.clientY - startY;
      travel = Math.max(travel, Math.abs(horizontal), Math.abs(vertical));
      if (!dragging) {
        if (travel < DRAG_SLOP) return;
        if (horizontal <= 0 || Math.abs(horizontal) <= Math.abs(vertical)) {
          suppressClick.current = true;
          reset();
          return;
        }
        dragging = true;
        suppressClick.current = true;
        root.dataset.kollabDrawerDrag = side;
        if (side === "left") {
          ignoreGestureOpenState.current = `true:${sessionOpen}`;
          setOpenMobile(true);
        } else {
          ignoreGestureOpenState.current = `${openMobile}:true`;
          onSessionOpenChange(true);
        }
      }
      distance = Math.max(0, horizontal);
      root.style.setProperty("--kollab-drawer-distance", `${distance}px`);
      if (next.cancelable) next.preventDefault();
    };
    const finish = (cancelled: boolean) => {
      window.removeEventListener("pointermove", move, true);
      window.removeEventListener("pointerup", up, true);
      window.removeEventListener("pointercancel", cancel, true);
      if (!dragging) {
        reset();
        return;
      }
      const drawer = target();
      const width = drawer?.getBoundingClientRect().width ?? Math.min(window.innerWidth * 0.85, 288);
      const open = drawerShouldOpen(distance, width, cancelled, travel);
      // Keep the sheet's own entry animation disabled after the drag settles.
      // Otherwise removing the drag styles starts that animation a second time.
      if (drawer && open) drawer.dataset.kollabDrawerHandled = "true";
      // Commit the dragged position before changing the transform, so the drawer settles from under the finger.
      drawer?.getBoundingClientRect();
      root.dataset.kollabDrawerDrag = `${side}-${open ? "open" : "closed"}`;
      settleTimer.current = window.setTimeout(() => {
        settleTimer.current = null;
        if (!open) close();
        reset();
      }, SETTLE_MS);
    };
    const up = (next: PointerEvent) => { if (next.pointerId === pointerId) finish(false); };
    const cancel = (next: PointerEvent) => { if (next.pointerId === pointerId) finish(true); };
    cleanup.current = reset;
    window.addEventListener("pointermove", move, { capture: true, passive: false });
    window.addEventListener("pointerup", up, true);
    window.addEventListener("pointercancel", cancel, true);
  };

  const handle = (side: Side, label: string) => (
    <button
      key={side}
      type="button"
      aria-label={`Open ${label}`}
      className={`pointer-events-none fixed top-[70%] z-40 h-36 w-14 -translate-y-1/2 touch-pan-y bg-transparent text-secondary dark:text-[#101010] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring ${side === "left" ? "left-0" : "right-0"}`}
      onPointerDown={(event) => start(event, side)}
      onClick={(event) => {
        if (event.detail !== 0 && suppressClick.current) {
          suppressClick.current = false;
          return;
        }
        if (openMobile || sessionOpen) return;
        if (side === "left") setOpenMobile(true); else onSessionOpenChange(true);
      }}
    >
      <svg
        aria-hidden="true"
        viewBox="0 0 20 84"
        preserveAspectRatio="none"
        className={`pointer-events-none absolute top-1/2 h-[128px] w-[36px] -translate-y-1/2 fill-current ${side === "left" ? "left-0" : "right-0 -scale-x-100"}`}
      >
        <path className="pointer-events-auto" d="M0 0 C0 13 2 18 8 25 C14 31 17 35 17 42 C17 49 14 53 8 59 C2 66 0 71 0 84 Z" />
      </svg>
    </button>
  );
  return <>{handle("left", "Agents")}{handle("right", "Session")}</>;
}
