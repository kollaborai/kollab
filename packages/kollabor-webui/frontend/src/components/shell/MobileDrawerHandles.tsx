import { useEffect, useRef, type PointerEvent as ReactPointerEvent } from "react";
import { useSidebar } from "@/components/ui/sidebar";

type Side = "left" | "right";
const SETTLE_MS = 220;

/** A tap opens the drawer; a short pull returns it to the edge. */
export function drawerShouldOpen(distance: number, width: number, cancelled = false, travel = distance): boolean {
  return !cancelled && (travel < 8 || distance >= Math.max(44, width * 0.25));
}

export function MobileDrawerHandles({ sessionOpen, onSessionOpenChange }: {
  sessionOpen: boolean;
  onSessionOpenChange: (open: boolean) => void;
}) {
  const { isMobile, openMobile, setOpenMobile } = useSidebar();
  const cleanup = useRef<(() => void) | null>(null);
  useEffect(() => () => cleanup.current?.(), []);
  useEffect(() => {
    if (!openMobile) document.querySelector<HTMLElement>('[data-sidebar="sidebar"][data-mobile="true"]')
      ?.removeAttribute("data-kollab-drawer-handled");
  }, [openMobile]);
  useEffect(() => {
    if (!sessionOpen) document.querySelector<HTMLElement>("[data-session-controls-sheet]")
      ?.removeAttribute("data-kollab-drawer-handled");
  }, [sessionOpen]);
  if (!isMobile) return null;

  const start = (event: ReactPointerEvent<HTMLButtonElement>, side: Side) => {
    if (!event.isPrimary || openMobile || sessionOpen) return;
    event.preventDefault();
    cleanup.current?.();
    const root = document.documentElement;
    const pointerId = event.pointerId;
    const startX = event.clientX;
    const startY = event.clientY;
    let distance = 0;
    let travel = 0;
    let timer: number | undefined;
    const close = () => side === "left" ? setOpenMobile(false) : onSessionOpenChange(false);
    const target = () => document.querySelector<HTMLElement>(side === "left"
      ? '[data-sidebar="sidebar"][data-mobile="true"]'
      : "[data-session-controls-sheet]");
    const reset = () => {
      window.removeEventListener("pointermove", move, true);
      window.removeEventListener("pointerup", up, true);
      window.removeEventListener("pointercancel", cancel, true);
      if (timer !== undefined) window.clearTimeout(timer);
      delete root.dataset.kollabDrawerDrag;
      root.style.removeProperty("--kollab-drawer-distance");
      cleanup.current = null;
    };
    const move = (next: PointerEvent) => {
      if (next.pointerId !== pointerId) return;
      distance = Math.max(0, side === "left" ? next.clientX - startX : startX - next.clientX);
      travel = Math.max(travel, Math.abs(next.clientX - startX), Math.abs(next.clientY - startY));
      root.style.setProperty("--kollab-drawer-distance", `${distance}px`);
      if (next.cancelable) next.preventDefault();
    };
    const finish = (cancelled: boolean) => {
      window.removeEventListener("pointermove", move, true);
      window.removeEventListener("pointerup", up, true);
      window.removeEventListener("pointercancel", cancel, true);
      const drawer = target();
      const width = drawer?.getBoundingClientRect().width ?? Math.min(window.innerWidth * 0.85, 288);
      const open = drawerShouldOpen(distance, width, cancelled, travel);
      // Keep the sheet's own entry animation disabled after the drag settles.
      // Otherwise removing the drag styles starts that animation a second time.
      if (drawer && open) drawer.dataset.kollabDrawerHandled = "true";
      // Commit the dragged position before changing the transform, so the drawer settles from under the finger.
      drawer?.getBoundingClientRect();
      root.dataset.kollabDrawerDrag = `${side}-${open ? "open" : "closed"}`;
      timer = window.setTimeout(() => {
        if (!open) close();
        reset();
      }, SETTLE_MS);
    };
    const up = (next: PointerEvent) => { if (next.pointerId === pointerId) finish(false); };
    const cancel = (next: PointerEvent) => { if (next.pointerId === pointerId) finish(true); };
    cleanup.current = reset;
    root.style.setProperty("--kollab-drawer-distance", "0px");
    root.dataset.kollabDrawerDrag = side;
    window.addEventListener("pointermove", move, { capture: true, passive: false });
    window.addEventListener("pointerup", up, true);
    window.addEventListener("pointercancel", cancel, true);
    if (side === "left") setOpenMobile(true); else onSessionOpenChange(true);
  };

  const handle = (side: Side, label: string) => (
    <button
      key={side}
      type="button"
      aria-label={`Open ${label}`}
      className={`fixed top-[70%] z-40 h-36 w-14 -translate-y-1/2 touch-none bg-transparent text-secondary dark:text-[#101010] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring ${side === "left" ? "left-0" : "right-0"}`}
      onPointerDown={(event) => start(event, side)}
      onClick={(event) => {
        if (event.detail !== 0 || openMobile || sessionOpen) return;
        if (side === "left") setOpenMobile(true); else onSessionOpenChange(true);
      }}
    >
      <svg
        aria-hidden="true"
        viewBox="0 0 20 84"
        preserveAspectRatio="none"
        className={`absolute top-1/2 h-[128px] w-[36px] -translate-y-1/2 fill-current ${side === "left" ? "left-0" : "right-0 -scale-x-100"}`}
      >
        <path d="M0 0 C0 13 2 18 8 25 C14 31 17 35 17 42 C17 49 14 53 8 59 C2 66 0 71 0 84 Z" />
      </svg>
    </button>
  );
  return <>{handle("left", "Agents")}{handle("right", "Session")}</>;
}
